from __future__ import annotations

from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formataddr
import html
import logging
import secrets
import smtplib
from urllib.parse import quote

import httpx

from app.core.config import settings
from app.services.email_utils import email_log_hash


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class EmailDeliveryResult:
    delivered: bool
    provider: str
    message_id: str | None = None
    error: str | None = None


def _sanitize_header_text(value: str | None, *, fallback: str = "") -> str:
    if not value:
        return fallback
    cleaned = " ".join(part.strip() for part in value.replace("\r", "\n").splitlines() if part.strip())
    return cleaned or fallback


def _is_safe_header_email(address: str | None) -> bool:
    if not address or not isinstance(address, str):
        return False
    if "\r" in address or "\n" in address:
        return False
    stripped = address.strip()
    if "," in stripped or ";" in stripped:
        return False
    return bool(stripped) and "@" in stripped and not any(ch.isspace() for ch in stripped)


def resolve_frontend_base_url() -> str:
    if settings.frontend_base_url:
        return settings.frontend_base_url.rstrip("/")
    if settings.cors_origins:
        return settings.cors_origins[0].rstrip("/")
    return "http://127.0.0.1:5173"


def build_verification_link(verification_token: str) -> str:
    encoded = quote(verification_token.strip(), safe="")
    return f"{resolve_frontend_base_url()}/verify-email#token={encoded}"


def build_invitation_link(invitation_id: int, invite_token: str) -> str:
    encoded = quote(invite_token.strip(), safe="")
    return f"{resolve_frontend_base_url()}/invitations/{invitation_id}#token={encoded}"


def send_email(
    *,
    to_email: str,
    subject: str,
    text_body: str,
    html_body: str | None = None,
) -> EmailDeliveryResult:
    provider = (settings.email_provider or "disabled").strip().lower()
    if provider == "disabled":
        return EmailDeliveryResult(delivered=False, provider="disabled")

    if not _is_safe_header_email(to_email) or not _is_safe_header_email(settings.email_from_address):
        logger.warning("Refused to send email with unsafe header address.")
        return EmailDeliveryResult(
            delivered=False,
            provider=provider,
            error="Invalid email header address",
        )

    safe_to = to_email.strip()
    safe_subject = _sanitize_header_text(subject, fallback="Redline Notification")

    if provider == "console":
        message_id = f"console-{secrets.token_hex(8)}"
        logger.info(
            "Email [console] message_id=%s to=%s subject=%r\n%s",
            message_id,
            safe_to,
            safe_subject,
            text_body,
        )
        return EmailDeliveryResult(delivered=True, provider="console", message_id=message_id)

    if provider == "smtp":
        return _send_via_smtp(
            to_email=safe_to,
            subject=safe_subject,
            text_body=text_body,
            html_body=html_body,
        )

    if provider == "resend":
        return _send_via_resend(
            to_email=safe_to,
            subject=safe_subject,
            text_body=text_body,
            html_body=html_body,
        )

    logger.warning("Unsupported email provider configured: %s", provider)
    return EmailDeliveryResult(delivered=False, provider=provider, error="Unsupported email provider")


def _format_delivery_error(exc: Exception) -> str:
    exc_name = type(exc).__name__
    smtp_code = getattr(exc, "smtp_code", None)
    if isinstance(smtp_code, int):
        return f"{exc_name} (smtp_code={smtp_code})"

    if isinstance(exc, smtplib.SMTPRecipientsRefused) and isinstance(exc.recipients, dict):
        for entry in exc.recipients.values():
            if isinstance(entry, tuple) and entry and isinstance(entry[0], int):
                return f"{exc_name} (smtp_code={entry[0]})"

    response = getattr(exc, "response", None)
    http_status = getattr(response, "status_code", None)
    if isinstance(http_status, int):
        return f"{exc_name} (http_status={http_status})"

    return exc_name


def _send_via_smtp(
    *,
    to_email: str,
    subject: str,
    text_body: str,
    html_body: str | None,
) -> EmailDeliveryResult:
    host = settings.smtp_host
    if not host:
        return EmailDeliveryResult(delivered=False, provider="smtp", error="SMTP host is not configured")

    safe_from_name = _sanitize_header_text(settings.email_from_name, fallback="Redline")
    safe_from_addr = settings.email_from_address.strip()
    smtp_cls = smtplib.SMTP_SSL if settings.smtp_use_ssl else smtplib.SMTP
    try:
        message = EmailMessage()
        message["From"] = formataddr((safe_from_name, safe_from_addr))
        message["To"] = to_email
        message["Subject"] = subject
        message.set_content(text_body)
        if html_body:
            message.add_alternative(html_body, subtype="html")

        with smtp_cls(host, settings.smtp_port, timeout=settings.email_timeout_seconds) as client:
            if not settings.smtp_use_ssl and settings.smtp_use_tls:
                client.starttls()
            if settings.smtp_username and settings.smtp_password:
                client.login(settings.smtp_username, settings.smtp_password)
            client.send_message(message)
        return EmailDeliveryResult(
            delivered=True,
            provider="smtp",
            message_id=f"smtp-{secrets.token_hex(8)}",
        )
    except Exception as exc:
        safe_error = _format_delivery_error(exc)
        logger.warning("SMTP email delivery failed email_hash=%s error=%s", email_log_hash(to_email), safe_error)
        return EmailDeliveryResult(delivered=False, provider="smtp", error=safe_error)


def _send_via_resend(
    *,
    to_email: str,
    subject: str,
    text_body: str,
    html_body: str | None,
) -> EmailDeliveryResult:
    api_key = settings.resend_api_key
    if not api_key:
        return EmailDeliveryResult(delivered=False, provider="resend", error="Resend API key is not configured")

    safe_from_name = _sanitize_header_text(settings.email_from_name, fallback="Redline")
    safe_from_addr = settings.email_from_address.strip()
    payload: dict[str, object] = {
        "from": formataddr((safe_from_name, safe_from_addr)),
        "to": [to_email],
        "subject": subject,
        "text": text_body,
    }
    if html_body:
        payload["html"] = html_body

    endpoint = f"{settings.resend_api_base_url.rstrip('/')}/emails"
    try:
        response = httpx.post(
            endpoint,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=settings.email_timeout_seconds,
        )
        response.raise_for_status()
        body = response.json()
        message_id = body.get("id") if isinstance(body, dict) else None
        return EmailDeliveryResult(
            delivered=True,
            provider="resend",
            message_id=str(message_id) if message_id else None,
        )
    except Exception as exc:
        safe_error = _format_delivery_error(exc)
        logger.warning("Resend email delivery failed email_hash=%s error=%s", email_log_hash(to_email), safe_error)
        return EmailDeliveryResult(delivered=False, provider="resend", error=safe_error)


def send_verification_email(
    *,
    to_email: str,
    display_name: str,
    verification_token: str,
) -> EmailDeliveryResult:
    verify_url = build_verification_link(verification_token)
    safe_name = _sanitize_header_text(display_name, fallback="there")
    subject = "Verify your Redline email address"
    text_body = (
        f"Hi {safe_name},\n\n"
        f"Please verify your email address for Redline by opening the link below:\n"
        f"{verify_url}\n\n"
        f"This link expires in {settings.email_verification_ttl_hours} hours. "
        f"If you did not create a Redline account, you can safely ignore this email.\n"
    )
    html_body = (
        f"<p>Hi {html.escape(safe_name)},</p>"
        f"<p>Please verify your email address for Redline:</p>"
        f'<p><a href="{html.escape(verify_url, quote=True)}">Verify Email Address</a></p>'
        f"<p>This link expires in {settings.email_verification_ttl_hours} hours. "
        f"If you did not create a Redline account, you can safely ignore this email.</p>"
    )
    return send_email(
        to_email=to_email,
        subject=subject,
        text_body=text_body,
        html_body=html_body,
    )


def send_project_invitation_email(
    *,
    to_email: str,
    project_name: str,
    inviter_name: str,
    role: str,
    invitation_id: int,
    invite_token: str,
) -> EmailDeliveryResult:
    invite_url = build_invitation_link(invitation_id, invite_token)
    safe_inviter = _sanitize_header_text(inviter_name, fallback="A teammate")
    safe_project = _sanitize_header_text(project_name, fallback="a Redline project")
    safe_role = _sanitize_header_text(role, fallback="member")
    subject = f'You are invited to join "{safe_project}" on Redline'
    text_body = (
        f"{safe_inviter} invited you to join \"{safe_project}\" as {safe_role} on Redline.\n\n"
        f"Open this link to review and accept the invitation:\n"
        f"{invite_url}\n\n"
        f"This invitation expires in {settings.invitation_ttl_days} days.\n"
    )
    html_body = (
        f"<p><strong>{html.escape(safe_inviter)}</strong> invited you to join "
        f"<strong>{html.escape(safe_project)}</strong> as <strong>{html.escape(safe_role)}</strong> on Redline.</p>"
        f'<p><a href="{html.escape(invite_url, quote=True)}">Review Invitation</a></p>'
        f"<p>This invitation expires in {settings.invitation_ttl_days} days.</p>"
    )
    return send_email(
        to_email=to_email,
        subject=subject,
        text_body=text_body,
        html_body=html_body,
    )
