from dataclasses import dataclass
import hmac
import logging
import threading

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import (
    PBKDF2_ITERATIONS,
    create_access_token,
    create_email_verification_token,
    generate_csrf_token,
    hash_password,
    verify_email_verification_token,
    verify_password,
)
from app.models import ProjectInvitation, User
from app.schemas.auth import (
    AuthGoogleRequest,
    AuthLoginRequest,
    AuthRegisterRequest,
    UserPasswordChangeRequest,
    UserPasswordSetRequest,
    UserProfileUpdateRequest,
)
from app.services import email as email_service
from app.services.email_utils import email_log_hash as _email_log_hash
from app.services.email_utils import normalize_email
from app.services import project_invitations as project_invitation_service


logger = logging.getLogger(__name__)
GOOGLE_ID_TOKEN_CLOCK_SKEW_SECONDS = 10
GOOGLE_CERT_FETCH_TIMEOUT_SECONDS = 10.0
_google_auth_request_lock = threading.Lock()
_google_auth_request: object | None = None
# Fixed dummy PBKDF2-SHA256 hash using the same iteration count as real hashes,
# so unknown-email and passwordless logins spend comparable CPU time.
_DUMMY_PASSWORD_HASH = (
    f"pbkdf2_sha256${PBKDF2_ITERATIONS}$00000000000000000000000000000000$"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
)


@dataclass(frozen=True)
class GoogleAuthResult:
    user: User
    password_removed: bool = False


def get_user_by_email(session: Session, email: str) -> User | None:
    return session.scalar(select(User).where(User.email == normalize_email(email)))


def get_user_by_google_sub(session: Session, google_sub: str) -> User | None:
    return session.scalar(select(User).where(User.google_sub == google_sub))


def register_user(
    session: Session,
    payload: AuthRegisterRequest,
    *,
    dispatch_verification: bool = True,
) -> User:
    email = normalize_email(payload.email)
    existing_user = get_user_by_email(session, email)
    if existing_user is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="User already exists")

    user = User(
        email=email,
        display_name=payload.display_name.strip(),
        password_hash=hash_password(payload.password),
        email_verified=False,
        is_active=True,
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    if dispatch_verification:
        dispatch_verification_email(user)
    return user


def dispatch_verification_email_for_identity(
    *,
    user_id: int,
    email: str,
    display_name: str,
) -> email_service.EmailDeliveryResult:
    verification_token = create_email_verification_token(
        user_id,
        email,
    )
    return email_service.send_verification_email(
        to_email=email,
        display_name=display_name,
        verification_token=verification_token,
    )


def dispatch_verification_email(user: User) -> email_service.EmailDeliveryResult:
    if user.email_verified:
        return email_service.EmailDeliveryResult(delivered=False, provider=settings.email_provider)
    return dispatch_verification_email_for_identity(
        user_id=user.id,
        email=user.email,
        display_name=user.display_name,
    )


def verify_user_email(session: Session, token: str, *, current_user: User) -> User:
    try:
        claims = verify_email_verification_token(token)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    if (
        claims.user_id != current_user.id
        or not current_user.is_active
        or normalize_email(current_user.email) != claims.email
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid verification token",
        )

    if not current_user.email_verified:
        current_user.email_verified = True
        session.add(current_user)
        session.commit()
        session.refresh(current_user)
        logger.info("Auth event: email_verified user_id=%s", current_user.id)
    return current_user


def authenticate_user(session: Session, payload: AuthLoginRequest) -> User:
    user = get_user_by_email(session, payload.email)
    has_stored_password = bool(user is not None and user.password_hash)
    password_hash = user.password_hash if has_stored_password else _DUMMY_PASSWORD_HASH
    password_valid = verify_password(payload.password, password_hash)
    if not has_stored_password or not password_valid:
        logger.warning(
            "Auth event: login_failed method=password email_hash=%s reason=invalid_credentials",
            _email_log_hash(payload.email),
        )
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")
    if not user.is_active:
        logger.warning(
            "Auth event: login_failed method=password user_id=%s email_hash=%s reason=inactive_user",
            user.id,
            _email_log_hash(payload.email),
        )
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="User is inactive")
    logger.info("Auth event: login_success user_id=%s method=password", user.id)
    return user


def _is_verified_email_claim(value: object) -> bool:
    return value is True or (isinstance(value, str) and value.lower() == "true")


def _safe_display_name(name: object, email: str) -> str:
    if isinstance(name, str) and name.strip():
        return name.strip()[:255]
    return email.split("@", 1)[0][:255] or "Google User"


def _normalize_google_client_id(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = value.strip()
    if len(normalized) >= 2 and (
        (normalized[0] == '"' and normalized[-1] == '"')
        or (normalized[0] == "'" and normalized[-1] == "'")
    ):
        normalized = normalized[1:-1].strip()
    return normalized or None


def _classify_google_verification_error(exc: Exception) -> str:
    message = str(exc).lower()
    if "audience" in message:
        return "audience_mismatch"
    if "used too early" in message or "expired" in message:
        return "token_timing"
    if "issuer" in message:
        return "invalid_issuer"
    return "invalid_credential"


def _get_google_auth_request(google_requests_module):
    global _google_auth_request
    if _google_auth_request is not None:
        return _google_auth_request
    with _google_auth_request_lock:
        if _google_auth_request is not None:
            return _google_auth_request
        import requests

        class _BoundedTimeoutSession(requests.Session):
            def request(self, method, url, *args, **kwargs):
                timeout = kwargs.get("timeout")
                if timeout is None:
                    kwargs["timeout"] = GOOGLE_CERT_FETCH_TIMEOUT_SECONDS
                elif isinstance(timeout, (int, float)):
                    kwargs["timeout"] = min(timeout, GOOGLE_CERT_FETCH_TIMEOUT_SECONDS)
                return super().request(method, url, *args, **kwargs)

        _google_auth_request = google_requests_module.Request(session=_BoundedTimeoutSession())
        return _google_auth_request


def verify_google_credential(credential: str) -> dict[str, object]:
    google_client_id = _normalize_google_client_id(settings.google_client_id)
    if not google_client_id:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Google login is not configured")

    try:
        from google.auth import exceptions as google_auth_exceptions
        from google.auth.transport import requests as google_requests
        from google.oauth2 import id_token
    except ImportError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Google login is not available") from exc

    try:
        claims = id_token.verify_oauth2_token(
            credential,
            _get_google_auth_request(google_requests),
            google_client_id,
            clock_skew_in_seconds=GOOGLE_ID_TOKEN_CLOCK_SKEW_SECONDS,
        )
    except google_auth_exceptions.TransportError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Google login is temporarily unavailable",
        ) from exc
    except (google_auth_exceptions.GoogleAuthError, ValueError) as exc:
        reason = _classify_google_verification_error(exc)
        logger.warning("Auth event: login_failed method=google reason=%s", reason)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid Google credential") from exc

    issuer = claims.get("iss")
    if issuer not in {"accounts.google.com", "https://accounts.google.com"}:
        logger.warning("Auth event: login_failed method=google reason=invalid_issuer")
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid Google credential")

    return claims


def authenticate_google_user_with_result(session: Session, payload: AuthGoogleRequest) -> GoogleAuthResult:
    claims = verify_google_credential(payload.credential.strip())
    google_sub = claims.get("sub")
    email_claim = claims.get("email")

    if not isinstance(google_sub, str) or not google_sub.strip():
        logger.warning("Auth event: login_failed method=google reason=invalid_claims")
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid Google credential")
    if not isinstance(email_claim, str) or not email_claim.strip():
        logger.warning("Auth event: login_failed method=google reason=invalid_claims")
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid Google credential")
    if not _is_verified_email_claim(claims.get("email_verified")):
        logger.warning(
            "Auth event: login_failed method=google email_hash=%s reason=unverified_email",
            _email_log_hash(email_claim),
        )
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Google email is not verified")

    email = normalize_email(email_claim)
    google_sub = google_sub.strip()
    linked_user = get_user_by_google_sub(session, google_sub)
    if linked_user is not None and linked_user.email != email:
        logger.warning(
            "Auth event: login_failed method=google email_hash=%s reason=google_already_linked",
            _email_log_hash(email),
        )
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Google account is already linked")

    user = get_user_by_email(session, email)
    if user is not None:
        if user.google_sub and user.google_sub != google_sub:
            logger.warning(
                "Auth event: login_failed method=google user_id=%s email_hash=%s reason=google_subject_mismatch",
                user.id,
                _email_log_hash(email),
            )
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Google account is already linked")
        if not user.is_active:
            logger.warning(
                "Auth event: login_failed method=google user_id=%s email_hash=%s reason=inactive_user",
                user.id,
                _email_log_hash(email),
            )
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="User is inactive")
        changed = False
        password_removed = False
        google_linked = False
        if not user.email_verified:
            if user.password_hash is not None:
                user.password_hash = None
                user.token_version += 1
                password_removed = True
            user.email_verified = True
            changed = True
        if not user.google_sub:
            user.google_sub = google_sub
            google_linked = True
            changed = True
        if changed:
            session.commit()
            session.refresh(user)
        if password_removed:
            logger.info("Auth event: password_removed user_id=%s reason=google_login_unverified_email", user.id)
        if google_linked:
            logger.info("Auth event: google_linked user_id=%s", user.id)
        logger.info("Auth event: login_success user_id=%s method=google", user.id)
        return GoogleAuthResult(user=user, password_removed=password_removed)

    user = User(
        email=email,
        display_name=_safe_display_name(claims.get("name"), email),
        password_hash=None,
        google_sub=google_sub,
        email_verified=True,
        is_active=True,
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    logger.info("Auth event: google_linked user_id=%s", user.id)
    logger.info("Auth event: login_success user_id=%s method=google", user.id)
    return GoogleAuthResult(user=user, password_removed=False)


def authenticate_google_user(session: Session, payload: AuthGoogleRequest) -> User:
    return authenticate_google_user_with_result(session, payload).user


def update_current_user_profile(session: Session, user: User, payload: UserProfileUpdateRequest) -> User:
    display_name = payload.display_name.strip()
    if not display_name:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Display name is required")

    user.display_name = display_name
    session.commit()
    session.refresh(user)
    return user


def change_current_user_password(session: Session, user: User, payload: UserPasswordChangeRequest) -> User:
    if not user.password_hash:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password sign-in is not enabled for this account",
        )
    if not verify_password(payload.current_password, user.password_hash):
        logger.warning(
            "Auth event: password_change_failed user_id=%s reason=incorrect_current_password",
            user.id,
        )
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Current password is incorrect")

    user.password_hash = hash_password(payload.new_password)
    user.token_version += 1
    session.commit()
    session.refresh(user)
    logger.info("Auth event: password_changed user_id=%s", user.id)
    return user


def set_current_user_password(session: Session, user: User, payload: UserPasswordSetRequest) -> User:
    # Same test as UserRead.has_password, so the Account page and this endpoint agree.
    if user.has_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A password is already set for this account",
        )
    if not (user.google_sub and user.google_sub.strip()):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password setup is only available for Google-linked accounts",
        )

    user.password_hash = hash_password(payload.new_password)
    user.token_version += 1
    session.commit()
    session.refresh(user)
    logger.info("Auth event: password_set user_id=%s", user.id)
    return user


def can_use_email_bound_invitations(user: User) -> bool:
    return bool(user.email_verified or user.google_sub)


_can_use_email_bound_invitations = can_use_email_bound_invitations


def build_session_payload(session: Session, user: User) -> dict[str, object]:
    csrf_token = generate_csrf_token()
    pending_invitations = (
        project_invitation_service.list_pending_invitations_for_email(session, user.email)
        if _can_use_email_bound_invitations(user)
        else []
    )
    return {
        "token": create_access_token(user.id, token_version=user.token_version, csrf_token=csrf_token),
        "csrf_token": csrf_token,
        "user": user,
        "pending_project_invitations": pending_invitations,
    }


def _get_actionable_invitation_for_user_or_404(
    session: Session,
    invitation_id: int,
    user: User,
    *,
    project_id: int | None = None,
    invite_token: str | None = None,
) -> ProjectInvitation:
    invitation = session.get(ProjectInvitation, invitation_id)
    if (
        invitation is None
        or invitation.status != "pending"
        or invitation.email != normalize_email(user.email)
        or (project_id is not None and invitation.project_id != project_id)
    ):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project invitation not found")

    if not _can_use_email_bound_invitations(user):
        normalized_token = (invite_token or "").strip()
        if not normalized_token or not invitation.invite_token_hash:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project invitation not found")
        provided_hash = project_invitation_service.hash_invite_token(normalized_token)
        if not hmac.compare_digest(provided_hash, invitation.invite_token_hash):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project invitation not found")

    if invitation.is_expired:
        raise HTTPException(status_code=status.HTTP_410_GONE, detail="Invitation has expired")

    return invitation


def accept_pending_project_invitation(
    session: Session,
    invitation_id: int,
    user: User,
    *,
    invite_token: str | None = None,
) -> dict[str, object]:
    invitation = _get_actionable_invitation_for_user_or_404(
        session,
        invitation_id,
        user,
        invite_token=invite_token,
    )

    member = project_invitation_service.accept_project_invitation(session, invitation, user.id)
    pending_invitations = (
        project_invitation_service.list_pending_invitations_for_email(session, user.email)
        if _can_use_email_bound_invitations(user)
        else []
    )
    return {
        "member": member,
        "pending_project_invitations": pending_invitations,
    }


def decline_pending_project_invitation(
    session: Session,
    invitation_id: int,
    user: User,
    *,
    project_id: int | None = None,
    invite_token: str | None = None,
) -> dict[str, object]:
    invitation = _get_actionable_invitation_for_user_or_404(
        session,
        invitation_id,
        user,
        project_id=project_id,
        invite_token=invite_token,
    )
    declined_email = invitation.email
    declined_project_id = invitation.project_id
    declined_role = invitation.role
    project_invitation_service.decline_project_invitation(session, invitation)
    pending_invitations = (
        project_invitation_service.list_pending_invitations_for_email(session, user.email)
        if _can_use_email_bound_invitations(user)
        else []
    )
    return {
        "invitation_id": invitation_id,
        "project_id": declined_project_id,
        "role": declined_role,
        "email": declined_email,
        "pending_project_invitations": pending_invitations,
    }
