import hashlib
import hmac
from ipaddress import ip_address

from fastapi import HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.services.rate_limit_store import hit_rate_limit_bucket_limits, hit_rate_limit_buckets


AUTH_RATE_LIMIT_MESSAGE = "Too many authentication attempts. Try again later."
INVITATION_EMAIL_RATE_LIMIT_MESSAGE = "Too many invitation emails sent. Try again later."


def get_client_ip(request: Request) -> str:
    trusted_hops = settings.trusted_proxy_hops
    if trusted_hops > 0:
        forwarded_for = request.headers.get("x-forwarded-for")
        if forwarded_for:
            parts = [part.strip() for part in forwarded_for.split(",") if part.strip()]
            if parts:
                candidate = parts[-trusted_hops] if len(parts) >= trusted_hops else parts[0]
                forwarded_ip = _normalize_client_ip(candidate)
                if forwarded_ip is not None:
                    return forwarded_ip

    peer_ip = _normalize_client_ip(request.client.host) if request.client else None
    return peer_ip or "unknown"


def _normalize_client_ip(host: str) -> str | None:
    # IPv6 zone identifiers are interface-local and can extend past the address length.
    if len(host) > 45 or "%" in host:
        return None
    try:
        return str(ip_address(host))
    except ValueError:
        return None


def enforce_password_login_rate_limit(session: Session, client_ip: str, email: str) -> None:
    retry_after = hit_rate_limit_buckets(
        session,
        (
            f"auth:login:ip:{client_ip}",
            _email_bucket_key("auth:login", email),
        ),
        max_attempts=settings.auth_login_rate_limit_max_attempts,
        window_seconds=settings.auth_rate_limit_window_seconds,
    )
    _raise_if_limited(retry_after)


def enforce_register_rate_limit(session: Session, client_ip: str, email: str) -> None:
    retry_after = hit_rate_limit_buckets(
        session,
        (
            f"auth:register:ip:{client_ip}",
            _email_bucket_key("auth:register", email),
        ),
        max_attempts=settings.auth_register_rate_limit_max_attempts,
        window_seconds=settings.auth_rate_limit_window_seconds,
    )
    _raise_if_limited(retry_after)


def enforce_password_change_rate_limit(session: Session, client_ip: str, user_id: int) -> None:
    retry_after = hit_rate_limit_buckets(
        session,
        (
            f"auth:password-change:user:{user_id}",
            f"auth:password-change:user-ip:{user_id}:{client_ip}",
        ),
        max_attempts=settings.auth_password_change_rate_limit_max_attempts,
        window_seconds=settings.auth_rate_limit_window_seconds,
    )
    _raise_if_limited(retry_after)


def enforce_google_login_rate_limit(session: Session, client_ip: str) -> None:
    retry_after = hit_rate_limit_buckets(
        session,
        (f"auth:google:ip:{client_ip}",),
        max_attempts=settings.auth_google_rate_limit_max_attempts,
        window_seconds=settings.auth_rate_limit_window_seconds,
    )
    _raise_if_limited(retry_after)


def enforce_avatar_upload_rate_limit(session: Session, client_ip: str, user_id: int) -> None:
    retry_after = hit_rate_limit_buckets(
        session,
        (
            f"auth:avatar-upload:user:{user_id}",
            f"auth:avatar-upload:user-ip:{user_id}:{client_ip}",
        ),
        max_attempts=settings.auth_avatar_upload_rate_limit_max_attempts,
        window_seconds=settings.auth_rate_limit_window_seconds,
    )
    _raise_if_limited(retry_after)


def enforce_email_verification_rate_limit(session: Session, client_ip: str, user_id: int) -> None:
    retry_after = hit_rate_limit_buckets(
        session,
        (
            f"auth:email-verify-send:user:{user_id}",
            f"auth:email-verify-send:user-ip:{user_id}:{client_ip}",
        ),
        max_attempts=settings.auth_email_verification_rate_limit_max_attempts,
        window_seconds=settings.auth_rate_limit_window_seconds,
    )
    _raise_if_limited(retry_after)


def enforce_email_verify_token_rate_limit(session: Session, client_ip: str) -> None:
    retry_after = hit_rate_limit_buckets(
        session,
        (f"auth:email-verify-confirm:ip:{client_ip}",),
        max_attempts=max(10, settings.auth_email_verification_rate_limit_max_attempts * 2),
        window_seconds=settings.auth_rate_limit_window_seconds,
    )
    _raise_if_limited(retry_after)


def check_invitation_email_rate_limit(
    session: Session,
    *,
    actor_user_id: int,
    project_id: int,
    recipient_email: str,
) -> int | None:
    return hit_rate_limit_bucket_limits(
        session,
        (
            (f"invite-email:actor:{actor_user_id}", settings.invitation_email_rate_limit_per_actor),
            (f"invite-email:project:{project_id}", settings.invitation_email_rate_limit_per_project),
            (
                _email_bucket_key("invite-email:recipient", recipient_email),
                settings.invitation_email_rate_limit_per_recipient,
            ),
        ),
        window_seconds=settings.invitation_email_rate_limit_window_seconds,
    )


def enforce_invitation_email_rate_limit(
    session: Session,
    *,
    actor_user_id: int,
    project_id: int,
    recipient_email: str,
) -> None:
    retry_after = check_invitation_email_rate_limit(
        session,
        actor_user_id=actor_user_id,
        project_id=project_id,
        recipient_email=recipient_email,
    )
    if retry_after is not None:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=INVITATION_EMAIL_RATE_LIMIT_MESSAGE,
            headers={"Retry-After": str(retry_after)},
        )


def _normalize_email(email: str) -> str:
    return email.strip().lower()


def _email_bucket_key(scope: str, email: str) -> str:
    digest = hmac.new(
        settings.auth_secret.encode("utf-8"),
        _normalize_email(email).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return f"{scope}:email-hmac-sha256:{digest}"


def _raise_if_limited(retry_after: int | None) -> None:
    if retry_after is None:
        return
    raise HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail=AUTH_RATE_LIMIT_MESSAGE,
        headers={"Retry-After": str(retry_after)},
    )
