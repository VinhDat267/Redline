from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock

import pytest

from app.core.config import Settings, settings
from app.models import User


def test_email_provider_settings_validation():
    disabled = Settings(_env_file=None, email_provider="disabled")
    assert disabled.email_provider == "disabled"

    console = Settings(_env_file=None, email_provider="console")
    assert console.email_provider == "console"

    with pytest.raises(ValueError, match="REDLINE_SMTP_HOST"):
        Settings(_env_file=None, email_provider="smtp", smtp_host="")

    with pytest.raises(ValueError, match="REDLINE_RESEND_API_KEY"):
        Settings(_env_file=None, email_provider="resend", resend_api_key="")

    with pytest.raises(ValueError, match="REDLINE_EMAIL_PROVIDER"):
        Settings(_env_file=None, email_provider="carrier-pigeon")


def test_email_service_supports_disabled_console_smtp_and_resend(monkeypatch):
    from app.services import email as email_service

    # 1. Disabled mode is a graceful no-op.
    monkeypatch.setattr(settings, "email_provider", "disabled")
    disabled_res = email_service.send_email(
        to_email="user@example.com",
        subject="Hello",
        text_body="Plain text",
    )
    assert disabled_res.delivered is False
    assert disabled_res.provider == "disabled"

    # 2. Console mode logs without external calls.
    monkeypatch.setattr(settings, "email_provider", "console")
    console_res = email_service.send_email(
        to_email="user@example.com",
        subject="Verify",
        text_body="Click link",
    )
    assert console_res.delivered is True
    assert console_res.provider == "console"
    assert console_res.message_id

    # 3. SMTP mode invokes smtplib.SMTP with STARTTLS and login.
    smtp_client = MagicMock()
    smtp_cm = MagicMock()
    smtp_cm.__enter__.return_value = smtp_client
    smtp_ctor = MagicMock(return_value=smtp_cm)
    monkeypatch.setattr(email_service.smtplib, "SMTP", smtp_ctor)
    monkeypatch.setattr(settings, "email_provider", "smtp")
    monkeypatch.setattr(settings, "smtp_host", "smtp.example.com")
    monkeypatch.setattr(settings, "smtp_port", 587)
    monkeypatch.setattr(settings, "smtp_username", "mailer")
    monkeypatch.setattr(settings, "smtp_password", "secret")
    monkeypatch.setattr(settings, "smtp_use_tls", True)
    monkeypatch.setattr(settings, "smtp_use_ssl", False)

    smtp_res = email_service.send_email(
        to_email="alice@example.com",
        subject="Invite",
        text_body="Join project",
        html_body="<p>Join project</p>",
    )
    assert smtp_res.delivered is True
    assert smtp_res.provider == "smtp"
    smtp_ctor.assert_called_once_with("smtp.example.com", 587, timeout=settings.email_timeout_seconds)
    smtp_client.starttls.assert_called_once()
    smtp_client.login.assert_called_once_with("mailer", "secret")
    smtp_client.send_message.assert_called_once()

    # 4. Resend HTTP API mode sends Bearer token & JSON payload.
    captured_posts: list[dict] = []

    class FakeResponse:
        status_code = 200

        def json(self):
            return {"id": "re_123456"}

        def raise_for_status(self):
            return None

    def fake_post(url, *, headers, json, timeout):
        captured_posts.append({"url": url, "headers": headers, "json": json, "timeout": timeout})
        return FakeResponse()

    monkeypatch.setattr(email_service.httpx, "post", fake_post)
    monkeypatch.setattr(settings, "email_provider", "resend")
    monkeypatch.setattr(settings, "resend_api_key", "re_test_key")
    monkeypatch.setattr(settings, "email_from_address", "noreply@redline.app")
    monkeypatch.setattr(settings, "email_from_name", "Redline")

    resend_res = email_service.send_email(
        to_email="bob@example.com",
        subject="Verify your email",
        text_body="Verify link",
        html_body="<p>Verify link</p>",
    )
    assert resend_res.delivered is True
    assert resend_res.provider == "resend"
    assert resend_res.message_id == "re_123456"
    assert len(captured_posts) == 1
    assert captured_posts[0]["url"].endswith("/emails")
    assert captured_posts[0]["headers"]["Authorization"] == "Bearer re_test_key"
    assert captured_posts[0]["json"]["to"] == ["bob@example.com"]


def test_registration_dispatches_verification_email_and_verify_email_unlocks_invitations(
    client,
    session_factory,
    monkeypatch,
):
    from app.core import security
    from app.services import email as email_service

    sent_emails: list[dict] = []

    def capture_send_email(*, to_email, subject, text_body, html_body=None):
        sent_emails.append(
            {
                "to_email": to_email,
                "subject": subject,
                "text_body": text_body,
                "html_body": html_body,
            }
        )
        return email_service.EmailDeliveryResult(delivered=True, provider="console", message_id="msg-1")

    monkeypatch.setattr(email_service, "send_email", capture_send_email)
    monkeypatch.setattr(settings, "email_provider", "console")
    monkeypatch.setattr(settings, "frontend_base_url", "https://app.redline.test")

    reg = client.post(
        "/api/v1/auth/register",
        json={
            "email": "verifyme@example.com",
            "display_name": "Verify Me",
            "password": "password123",
        },
    )
    assert reg.status_code == 201
    user_data = reg.json()["data"]["user"]
    csrf_token = reg.json()["data"]["csrf_token"]
    assert user_data["email_verified"] is False
    assert len(sent_emails) == 1
    assert sent_emails[0]["to_email"] == "verifyme@example.com"
    assert "https://app.redline.test/verify-email#token=" in sent_emails[0]["text_body"]

    # Extract token from the email body.
    token = sent_emails[0]["text_body"].split("/verify-email#token=", 1)[1].split()[0].strip()

    # Verification token must NOT be accepted as an access token.
    with pytest.raises(ValueError):
        security.verify_access_token(token)

    # Resend verification sends a fresh email.
    resend = client.post(
        "/api/v1/auth/resend-verification",
        headers={"X-CSRF-Token": csrf_token},
    )
    assert resend.status_code == 200
    assert resend.json()["data"]["email_sent"] is True
    assert resend.json()["data"]["already_verified"] is False
    assert len(sent_emails) == 2

    # Invalid token fails with 400.
    bad_verify = client.post(
        "/api/v1/auth/verify-email",
        json={"token": "not-a-valid-token-at-all"},
    )
    assert bad_verify.status_code == 400

    # Valid token verifies user email.
    ok_verify = client.post(
        "/api/v1/auth/verify-email",
        json={"token": token},
    )
    assert ok_verify.status_code == 200
    assert ok_verify.json()["data"]["verified"] is True
    assert ok_verify.json()["data"]["user"]["email_verified"] is True

    with session_factory() as session:
        user = session.get(User, user_data["id"])
        assert user is not None and user.email_verified is True

    # Resend after verification is a clean no-op.
    resend_after = client.post(
        "/api/v1/auth/resend-verification",
        headers={"X-CSRF-Token": csrf_token},
    )
    assert resend_after.status_code == 200
    assert resend_after.json()["data"]["already_verified"] is True
    assert resend_after.json()["data"]["email_sent"] is False

    # Expired token fails with 400.
    expired_token = security.create_email_verification_token(
        user_data["id"],
        "verifyme@example.com",
        token_version=0,
        expires_at=datetime.now(UTC) - timedelta(minutes=5),
    )
    exp_verify = client.post("/api/v1/auth/verify-email", json={"token": expired_token})
    assert exp_verify.status_code == 400


def test_project_invitation_sends_email_with_hash_link_and_preserves_shareable_token(
    client,
    auth_headers,
    monkeypatch,
):
    from app.services import email as email_service

    sent_emails: list[dict] = []

    def capture_send_email(*, to_email, subject, text_body, html_body=None):
        sent_emails.append(
            {
                "to_email": to_email,
                "subject": subject,
                "text_body": text_body,
                "html_body": html_body,
            }
        )
        return email_service.EmailDeliveryResult(delivered=True, provider="console", message_id="inv-1")

    monkeypatch.setattr(email_service, "send_email", capture_send_email)
    monkeypatch.setattr(settings, "email_provider", "console")
    monkeypatch.setattr(settings, "frontend_base_url", "https://app.redline.test")

    proj = client.post("/api/v1/projects", json={"name": "Email Invite Deal"}, headers=auth_headers)
    assert proj.status_code == 201
    project_id = proj.json()["data"]["id"]

    inv_resp = client.post(
        f"/api/v1/projects/{project_id}/members",
        json={"user_email": "partner@example.com", "role": "reviewer"},
        headers=auth_headers,
    )
    assert inv_resp.status_code == 201
    data = inv_resp.json()["data"]
    assert data["result_type"] == "invitation_created"
    assert data["invite_token"]
    assert data["email_sent"] is True

    assert len(sent_emails) == 1
    assert sent_emails[0]["to_email"] == "partner@example.com"
    assert "Email Invite Deal" in sent_emails[0]["subject"]
    expected_link = f"https://app.redline.test/invitations/{data['invitation']['id']}#token={data['invite_token']}"
    assert expected_link in sent_emails[0]["text_body"]

    # When provider is disabled, invite still succeeds and returns shareable token with email_sent=False.
    monkeypatch.setattr(settings, "email_provider", "disabled")
    monkeypatch.setattr(
        email_service,
        "send_email",
        lambda **kwargs: email_service.EmailDeliveryResult(delivered=False, provider="disabled"),
    )
    inv2 = client.post(
        f"/api/v1/projects/{project_id}/members",
        json={"user_email": "fallback@example.com", "role": "viewer"},
        headers=auth_headers,
    )
    assert inv2.status_code == 201
    assert inv2.json()["data"]["invite_token"]
    assert inv2.json()["data"]["email_sent"] is False


def test_email_verification_unlocks_email_bound_invitations_and_invalidates_after_password_change(
    client,
    auth_headers,
    monkeypatch,
):
    from app.core import security
    from app.services import email as email_service

    # Simulate Resend transport error — registration must still succeed cleanly.
    def failing_post(*args, **kwargs):
        raise RuntimeError("Resend upstream 503")

    monkeypatch.setattr(email_service.httpx, "post", failing_post)
    monkeypatch.setattr(settings, "email_provider", "resend")
    monkeypatch.setattr(settings, "resend_api_key", "re_test_key")

    # Owner creates a project and invites a local user who hasn't verified email yet.
    proj = client.post("/api/v1/projects", json={"name": "Verified Unlock Project"}, headers=auth_headers)
    assert proj.status_code == 201
    project_id = proj.json()["data"]["id"]

    inv = client.post(
        f"/api/v1/projects/{project_id}/members",
        json={"user_email": "unlock@example.com", "role": "reviewer"},
        headers=auth_headers,
    )
    assert inv.status_code == 201
    assert inv.json()["data"]["email_sent"] is False

    # Invitee registers locally (email_verified=False).
    reg = client.post(
        "/api/v1/auth/register",
        json={
            "email": "unlock@example.com",
            "display_name": "Unlock User",
            "password": "password123",
        },
    )
    assert reg.status_code == 201
    invitee_user = reg.json()["data"]["user"]
    invitee_csrf = reg.json()["data"]["csrf_token"]
    assert invitee_user["email_verified"] is False
    assert reg.json()["data"]["pending_project_invitations"] == []

    # Before verification, my-invitations returns empty list.
    before = client.get("/api/v1/auth/my-invitations")
    assert before.status_code == 200
    assert before.json()["data"] == []

    # Create a verification token, then change password (bumps token_version).
    stale_token = security.create_email_verification_token(
        invitee_user["id"],
        invitee_user["email"],
        token_version=0,
    )
    pw_change = client.post(
        "/api/v1/auth/me/password",
        headers={"X-CSRF-Token": invitee_csrf},
        json={"current_password": "password123", "new_password": "newpassword456"},
    )
    assert pw_change.status_code == 200

    # Stale token from before password change is rejected.
    assert client.post("/api/v1/auth/verify-email", json={"token": stale_token}).status_code == 400

    # Fresh token with updated token_version=1 verifies the user and unlocks email-bound invitations.
    fresh_token = security.create_email_verification_token(
        invitee_user["id"],
        invitee_user["email"],
        token_version=1,
    )
    assert client.post("/api/v1/auth/verify-email", json={"token": fresh_token}).status_code == 200

    after = client.get("/api/v1/auth/my-invitations")
    assert after.status_code == 200
    assert len(after.json()["data"]) == 1
    assert after.json()["data"][0]["project_id"] == project_id

