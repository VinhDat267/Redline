import logging
import re

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Query, Request, Response, UploadFile, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user, get_db_session
from app.core.config import settings
from app.core.security import clear_auth_session_cookie, set_auth_session_cookie
from app.models import User
from app.schemas.auth import (
    AuthEmailVerificationRead,
    AuthGoogleRequest,
    AuthLoginRequest,
    AuthRegisterRequest,
    AuthResendVerificationRead,
    AuthSessionRead,
    AuthVerifyEmailRequest,
    GoogleAuthSessionRead,
    PendingProjectInvitationAcceptanceRead,
    ProjectInvitationAcceptRequest,
    UserPasswordChangeRead,
    UserPasswordChangeRequest,
    UserPasswordSetRequest,
    UserProfileUpdateRequest,
    UserRead,
)
from app.schemas.pagination import MAX_PAGE_LIMIT, build_pagination_meta, slice_sequence_page
from app.schemas.project_invitation import ProjectInvitationRead
from app.services import activity_logs as activity_log_service
from app.services import auth as auth_service
from app.services import auth_rate_limit
from app.services import avatar as avatar_service
from app.services import project_access as project_access_service
from app.services import project_invitations as project_invitation_service
from app.services.project_events import get_event_broker


logger = logging.getLogger(__name__)
router = APIRouter(tags=["auth"])


def _is_allowed_origin(origin: str) -> bool:
    if origin in settings.cors_origins:
        return True
    if settings.cors_origin_regex and re.fullmatch(settings.cors_origin_regex, origin):
        return True
    return False


def enforce_auth_entry_csrf_guard(request: Request) -> None:
    content_type = request.headers.get("content-type", "")
    media_type = content_type.split(";", 1)[0].strip().lower()
    if media_type != "application/json":
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Content-Type must be application/json",
        )

    origin = request.headers.get("origin")
    if origin is not None and not _is_allowed_origin(origin.strip()):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Origin not allowed",
        )


def _build_auth_session_response(
    response: Response,
    session_payload: dict[str, object],
    *,
    password_removed: bool | None = None,
) -> dict[str, object]:
    set_auth_session_cookie(response, str(session_payload["token"]))
    if password_removed is not None:
        session_data = GoogleAuthSessionRead(
            csrf_token=str(session_payload["csrf_token"]),
            user=UserRead.model_validate(session_payload["user"]),
            pending_project_invitations=session_payload["pending_project_invitations"],
            password_removed=password_removed,
        ).model_dump(mode="json")
    else:
        session_data = AuthSessionRead(
            csrf_token=str(session_payload["csrf_token"]),
            user=UserRead.model_validate(session_payload["user"]),
            pending_project_invitations=session_payload["pending_project_invitations"],
        ).model_dump(mode="json")
    return {"data": session_data}


def _finalize_password_update(database: Session, response: Response, user: User) -> dict[str, object]:
    get_event_broker().disconnect_user(user.id)
    session_payload = auth_service.build_session_payload(database, user)
    set_auth_session_cookie(response, str(session_payload["token"]))
    return {
        "data": UserPasswordChangeRead(
            user=UserRead.model_validate(user),
            csrf_token=str(session_payload["csrf_token"]),
        ).model_dump(mode="json")
    }


@router.post(
    "/auth/register",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(enforce_auth_entry_csrf_guard)],
)
def register_user(
    payload: AuthRegisterRequest,
    request: Request,
    response: Response,
    background_tasks: BackgroundTasks,
    database: Session = Depends(get_db_session),
):
    auth_rate_limit.enforce_register_rate_limit(
        database,
        auth_rate_limit.get_client_ip(request),
        payload.email,
    )
    user = auth_service.register_user(database, payload, dispatch_verification=False)
    if not user.email_verified:
        background_tasks.add_task(
            auth_service.dispatch_verification_email_for_identity,
            user_id=user.id,
            email=user.email,
            display_name=user.display_name,
            token_version=user.token_version,
        )
    session_payload = auth_service.build_session_payload(database, user)
    response_body = _build_auth_session_response(response, session_payload)
    database.rollback()
    return response_body


@router.post("/auth/login", dependencies=[Depends(enforce_auth_entry_csrf_guard)])
def login_user(
    payload: AuthLoginRequest,
    request: Request,
    response: Response,
    database: Session = Depends(get_db_session),
):
    auth_rate_limit.enforce_password_login_rate_limit(
        database,
        auth_rate_limit.get_client_ip(request),
        payload.email,
    )
    user = auth_service.authenticate_user(database, payload)
    session_payload = auth_service.build_session_payload(database, user)
    return _build_auth_session_response(response, session_payload)


@router.post("/auth/google", dependencies=[Depends(enforce_auth_entry_csrf_guard)])
def login_with_google(
    payload: AuthGoogleRequest,
    request: Request,
    response: Response,
    database: Session = Depends(get_db_session),
):
    auth_rate_limit.enforce_google_login_rate_limit(database, auth_rate_limit.get_client_ip(request))
    auth_result = auth_service.authenticate_google_user_with_result(database, payload)
    if auth_result.password_removed:
        get_event_broker().disconnect_user(auth_result.user.id)
    session_payload = auth_service.build_session_payload(database, auth_result.user)
    return _build_auth_session_response(
        response,
        session_payload,
        password_removed=auth_result.password_removed,
    )


@router.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout_user(
    response: Response,
    current_user: User = Depends(get_current_user),
    database: Session = Depends(get_db_session),
):
    current_user.token_version += 1
    database.add(current_user)
    database.commit()
    get_event_broker().disconnect_user(current_user.id)
    clear_auth_session_cookie(response)
    logger.info("Auth event: logout user_id=%s", current_user.id)
    return None


@router.post("/auth/verify-email", dependencies=[Depends(enforce_auth_entry_csrf_guard)])
def verify_email(
    payload: AuthVerifyEmailRequest,
    request: Request,
    database: Session = Depends(get_db_session),
):
    auth_rate_limit.enforce_email_verify_token_rate_limit(
        database,
        auth_rate_limit.get_client_ip(request),
    )
    user = auth_service.verify_user_email(database, payload.token)
    return {
        "data": AuthEmailVerificationRead(
            user=UserRead.model_validate(user),
            verified=True,
        ).model_dump(mode="json")
    }


@router.post("/auth/resend-verification")
def resend_verification_email(
    request: Request,
    current_user: User = Depends(get_current_user),
    database: Session = Depends(get_db_session),
):
    if current_user.email_verified:
        return {
            "data": AuthResendVerificationRead(
                email_sent=False,
                already_verified=True,
                provider=settings.email_provider,
            ).model_dump(mode="json")
        }

    user_id = current_user.id
    user_email = current_user.email
    user_display_name = current_user.display_name
    user_token_version = current_user.token_version
    auth_rate_limit.enforce_email_verification_rate_limit(
        database,
        auth_rate_limit.get_client_ip(request),
        user_id,
    )
    delivery = auth_service.dispatch_verification_email_for_identity(
        user_id=user_id,
        email=user_email,
        display_name=user_display_name,
        token_version=user_token_version,
    )
    return {
        "data": AuthResendVerificationRead(
            email_sent=delivery.delivered,
            already_verified=False,
            provider=delivery.provider,
        ).model_dump(mode="json")
    }


@router.get("/auth/me")
def read_current_user(current_user=Depends(get_current_user)):
    return {"data": UserRead.model_validate(current_user).model_dump(mode="json")}


@router.patch("/auth/me")
def update_current_user_profile(
    payload: UserProfileUpdateRequest,
    current_user: User = Depends(get_current_user),
    database: Session = Depends(get_db_session),
):
    user = auth_service.update_current_user_profile(database, current_user, payload)
    return {"data": UserRead.model_validate(user).model_dump(mode="json")}


@router.post("/auth/me/password")
def change_current_user_password(
    payload: UserPasswordChangeRequest,
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
    database: Session = Depends(get_db_session),
):
    auth_rate_limit.enforce_password_change_rate_limit(
        database,
        auth_rate_limit.get_client_ip(request),
        current_user.id,
    )
    user = auth_service.change_current_user_password(database, current_user, payload)
    return _finalize_password_update(database, response, user)


@router.post("/auth/me/password/set")
def set_current_user_password(
    payload: UserPasswordSetRequest,
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
    database: Session = Depends(get_db_session),
):
    auth_rate_limit.enforce_password_change_rate_limit(
        database,
        auth_rate_limit.get_client_ip(request),
        current_user.id,
    )
    user = auth_service.set_current_user_password(database, current_user, payload)
    return _finalize_password_update(database, response, user)


@router.post("/auth/project-invitations/{invitation_id}/accept")
def accept_project_invitation(
    invitation_id: int,
    payload: ProjectInvitationAcceptRequest | None = None,
    current_user: User = Depends(get_current_user),
    database: Session = Depends(get_db_session),
):
    acceptance_payload = auth_service.accept_pending_project_invitation(
        database,
        invitation_id,
        current_user,
        invite_token=payload.invite_token if payload is not None else None,
    )
    member = acceptance_payload["member"]
    accepted_project_id = member.project_id
    accepted_role = project_access_service.normalize_project_role(member.role)
    response_data = PendingProjectInvitationAcceptanceRead(
        member=member,
        pending_project_invitations=acceptance_payload["pending_project_invitations"],
    ).model_dump(mode="json")
    activity_log_service.record(
        database,
        project_id=accepted_project_id,
        user_id=current_user.id,
        action="accepted",
        entity_type="invitation",
        entity_id=invitation_id,
        description=f"{activity_log_service.member_label(current_user.display_name)} joined the project as {accepted_role}",
    )
    return {"data": response_data}


@router.get("/auth/my-invitations")
def list_my_pending_invitations(
    limit: int | None = Query(default=None, ge=1, le=MAX_PAGE_LIMIT),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    database: Session = Depends(get_db_session),
):
    if not auth_service.can_use_email_bound_invitations(current_user):
        return {
            "data": [],
            "meta": build_pagination_meta(total=0, count=0, limit=limit, offset=offset),
        }
    invitations = project_invitation_service.list_pending_invitations_for_email(database, current_user.email)
    page, meta = slice_sequence_page(invitations, limit=limit, offset=offset)
    return {
        "data": [ProjectInvitationRead.model_validate(inv).model_dump(mode="json") for inv in page],
        "meta": meta,
    }


@router.post("/auth/project-invitations/{invitation_id}/decline", status_code=status.HTTP_200_OK)
def decline_project_invitation(
    invitation_id: int,
    payload: ProjectInvitationAcceptRequest | None = None,
    current_user: User = Depends(get_current_user),
    database: Session = Depends(get_db_session),
):
    decline_payload = auth_service.decline_pending_project_invitation(
        database,
        invitation_id,
        current_user,
        invite_token=payload.invite_token if payload is not None else None,
    )
    response_data = {
        "pending_project_invitations": [
            ProjectInvitationRead.model_validate(inv).model_dump(mode="json")
            for inv in decline_payload["pending_project_invitations"]
        ]
    }
    declined_role = project_access_service.normalize_project_role(decline_payload.get("role"))
    activity_log_service.record(
        database,
        project_id=int(decline_payload["project_id"]),
        user_id=current_user.id,
        action="declined",
        entity_type="invitation",
        entity_id=invitation_id,
        description=f"{activity_log_service.member_label(current_user.display_name)} declined the {declined_role} invitation",
    )
    return {"data": response_data}


@router.post("/auth/me/avatar")
def upload_avatar(
    request: Request,
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    database: Session = Depends(get_db_session),
):
    auth_rate_limit.enforce_avatar_upload_rate_limit(
        database,
        auth_rate_limit.get_client_ip(request),
        current_user.id,
    )
    user = avatar_service.upload_avatar(database, current_user, file)
    return {"data": UserRead.model_validate(user).model_dump(mode="json")}


@router.delete("/auth/me/avatar")
def delete_avatar(
    current_user: User = Depends(get_current_user),
    database: Session = Depends(get_db_session),
):
    user = avatar_service.delete_avatar(database, current_user)
    return {"data": UserRead.model_validate(user).model_dump(mode="json")}
