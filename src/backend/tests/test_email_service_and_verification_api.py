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

    for bad_window in (0, -60):
        with pytest.raises(ValueError, match="REDLINE_INVITATION_EMAIL_RATE_LIMIT_WINDOW_SECONDS"):
            Settings(_env_file=None, invitation_email_rate_limit_window_seconds=bad_window)

    defaults = Settings(_env_file=None)
    assert defaults.invitation_email_rate_limit_window_seconds == 86400
    assert defaults.invitation_email_rate_limit_per_actor == 50
    assert defaults.invitation_email_rate_limit_per_project == 50
    assert defaults.invitation_email_rate_limit_per_recipient == 3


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

    # Invalid token with owner session fails with 400.
    bad_verify = client.post(
        "/api/v1/auth/verify-email",
        headers={"X-CSRF-Token": csrf_token},
        json={"token": "not-a-valid-token-at-all"},
    )
    assert bad_verify.status_code == 400

    # Valid token with owner session verifies user email.
    ok_verify = client.post(
        "/api/v1/auth/verify-email",
        headers={"X-CSRF-Token": csrf_token},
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
        expires_at=datetime.now(UTC) - timedelta(minutes=5),
    )
    exp_verify = client.post(
        "/api/v1/auth/verify-email",
        headers={"X-CSRF-Token": csrf_token},
        json={"token": expired_token},
    )
    assert exp_verify.status_code == 400


def _mark_user_verified(session_factory, email: str = "week7@example.com") -> None:
    from sqlalchemy import select

    with session_factory() as session:
        user = session.scalar(select(User).where(User.email == email))
        assert user is not None
        user.email_verified = True
        session.add(user)
        session.commit()


def test_project_invitation_sends_email_with_hash_link_and_preserves_shareable_token(
    client,
    auth_headers,
    session_factory,
    monkeypatch,
):
    from app.services import email as email_service

    _mark_user_verified(session_factory)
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


def test_email_verification_requires_owner_session_and_survives_logout_and_password_change(
    client,
    auth_headers,
    session_factory,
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

    # Create a verification token (not bound to token_version).
    verification_token = security.create_email_verification_token(
        invitee_user["id"],
        invitee_user["email"],
    )
    claims = security.verify_email_verification_token(verification_token)
    assert not hasattr(claims, "token_version")

    # Another user's session cannot verify this token (returns 400 Invalid verification token).
    wrong_user_resp = client.post(
        "/api/v1/auth/verify-email",
        headers=auth_headers,
        json={"token": verification_token},
    )
    assert wrong_user_resp.status_code == 400
    assert wrong_user_resp.json()["detail"] == "Invalid verification token"
    with session_factory() as session:
        refreshed = session.get(User, invitee_user["id"])
        assert refreshed is not None and refreshed.email_verified is False

    # Log out (increments token_version) -> unauthenticated verify returns 401.
    logout_resp = client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": invitee_csrf})
    assert logout_resp.status_code == 204
    anon_resp = client.post("/api/v1/auth/verify-email", json={"token": verification_token})
    assert anon_resp.status_code == 401

    # Sign back in -> change password (bumps token_version again) -> original link still works!
    relogin = client.post(
        "/api/v1/auth/login",
        json={"email": "unlock@example.com", "password": "password123"},
    )
    assert relogin.status_code == 200
    relogin_csrf = relogin.json()["data"]["csrf_token"]

    pw_change = client.post(
        "/api/v1/auth/me/password",
        headers={"X-CSRF-Token": relogin_csrf},
        json={"current_password": "password123", "new_password": "newpassword456"},
    )
    assert pw_change.status_code == 200
    new_csrf = pw_change.json()["data"]["csrf_token"]

    verify_ok = client.post(
        "/api/v1/auth/verify-email",
        headers={"X-CSRF-Token": new_csrf},
        json={"token": verification_token},
    )
    assert verify_ok.status_code == 200
    assert verify_ok.json()["data"]["verified"] is True
    assert verify_ok.json()["data"]["user"]["email_verified"] is True

    after = client.get("/api/v1/auth/my-invitations")
    assert after.status_code == 200
    assert len(after.json()["data"]) == 1
    assert after.json()["data"][0]["project_id"] == project_id


def test_email_header_crlf_sanitization_production_guards_console_body_and_link_rotation_resend(
    client,
    auth_headers,
    session_factory,
    monkeypatch,
    caplog,
):
    import logging
    from app.services import email as email_service

    _mark_user_verified(session_factory)

    # 1. Production config rejects console provider, .local sender, and non-HTTPS frontend_base_url.
    prod_base = dict(
        _env_file=None,
        environment="production",
        auth_secret="s" * 40,
        database_url="postgresql+psycopg://u:p@db.example.com:5432/redline",
        upload_storage_backend="persistent-local",
        cors_origins=("https://app.redline.example",),
        cors_origin_regex=None,
    )
    with pytest.raises(ValueError, match="console"):
        Settings(**prod_base, email_provider="console")
    with pytest.raises(ValueError, match="REDLINE_EMAIL_FROM_ADDRESS"):
        Settings(
            **prod_base,
            email_provider="resend",
            resend_api_key="re_live_123",
            email_from_address="noreply@redline.local",
        )
    with pytest.raises(ValueError, match="REDLINE_FRONTEND_BASE_URL"):
        Settings(
            **prod_base,
            email_provider="resend",
            resend_api_key="re_live_123",
            email_from_address="noreply@redline.example",
            frontend_base_url="http://localhost:5173",
        )
    with pytest.raises(ValueError, match="REDLINE_FRONTEND_BASE_URL"):
        Settings(
            **prod_base,
            email_provider="resend",
            resend_api_key="re_live_123",
            email_from_address="noreply@redline.example",
            frontend_base_url="https://",
        )

    # 2. Console mode logs text_body so devs can open verification/invitation links locally.
    monkeypatch.setattr(settings, "email_provider", "console")
    with caplog.at_level(logging.INFO):
        res = email_service.send_email(
            to_email="dev@example.com",
            subject="Verify",
            text_body="Open https://app.redline.test/verify-email#token=abc123",
        )
    assert res.delivered is True
    assert "https://app.redline.test/verify-email#token=abc123" in caplog.text

    # 3. SMTP & Resend sanitize CRLF in subjects/display names and reject CRLF in addresses without raising.
    smtp_client = MagicMock()
    smtp_cm = MagicMock()
    smtp_cm.__enter__.return_value = smtp_client
    monkeypatch.setattr(email_service.smtplib, "SMTP", MagicMock(return_value=smtp_cm))
    monkeypatch.setattr(settings, "email_provider", "smtp")
    monkeypatch.setattr(settings, "smtp_host", "smtp.example.com")
    monkeypatch.setattr(settings, "smtp_port", 587)
    monkeypatch.setattr(settings, "smtp_use_tls", False)
    monkeypatch.setattr(settings, "smtp_use_ssl", False)
    monkeypatch.setattr(settings, "email_from_name", "Redline\r\nBcc: evil@attacker.com")

    crlf_res = email_service.send_project_invitation_email(
        to_email="clean@example.com",
        project_name="Deal\r\nInjected-Header: yes",
        inviter_name="Owner\nName",
        role="reviewer",
        invitation_id=7,
        invite_token="tok-7",
    )
    assert crlf_res.delivered is True
    sent_msg = smtp_client.send_message.call_args[0][0]
    assert "\r" not in sent_msg["Subject"] and "\n" not in sent_msg["Subject"]
    assert "\r" not in sent_msg["From"] and "\n" not in sent_msg["From"]

    bad_addr = email_service.send_email(
        to_email="victim@example.com\r\nBcc: attacker@evil.com",
        subject="Hi",
        text_body="Body",
    )
    assert bad_addr.delivered is False

    multi_addr = email_service.send_email(
        to_email="victim@example.com,attacker@evil.com",
        subject="Hi",
        text_body="Body",
    )
    assert multi_addr.delivered is False

    # 4. Rotating an invitation link resends email with the new token and returns email_sent=True.
    sent_emails: list[dict] = []

    def capture_send_email(*, to_email, subject, text_body, html_body=None):
        sent_emails.append({"to_email": to_email, "subject": subject, "text_body": text_body})
        return email_service.EmailDeliveryResult(delivered=True, provider="console", message_id="rot-1")

    monkeypatch.setattr(email_service, "send_email", capture_send_email)
    monkeypatch.setattr(settings, "email_provider", "console")
    monkeypatch.setattr(settings, "frontend_base_url", "https://app.redline.test")

    proj = client.post("/api/v1/projects", json={"name": "Rotate Invite Project"}, headers=auth_headers)
    assert proj.status_code == 201
    project_id = proj.json()["data"]["id"]

    inv = client.post(
        f"/api/v1/projects/{project_id}/members",
        json={"user_email": "rotatee@example.com", "role": "reviewer"},
        headers=auth_headers,
    )
    assert inv.status_code == 201
    inv_id = inv.json()["data"]["invitation"]["id"]
    first_token = inv.json()["data"]["invite_token"]
    assert len(sent_emails) == 1

    # Default rotate (empty body) rotates link without emailing.
    plain_rot = client.post(
        f"/api/v1/projects/{project_id}/invitations/{inv_id}/link",
        headers=auth_headers,
    )
    assert plain_rot.status_code == 200
    plain_rot_data = plain_rot.json()["data"]
    assert plain_rot_data["invite_token"] != first_token
    assert plain_rot_data["email_sent"] is False
    assert len(sent_emails) == 1

    # Opt-in rotate with send_email=True resends email with the new token.
    rot = client.post(
        f"/api/v1/projects/{project_id}/invitations/{inv_id}/link",
        json={"send_email": True},
        headers=auth_headers,
    )
    assert rot.status_code == 200
    rot_data = rot.json()["data"]
    assert rot_data["invite_token"] != plain_rot_data["invite_token"]
    assert rot_data["email_sent"] is True
    assert len(sent_emails) == 2
    assert f"#token={rot_data['invite_token']}" in sent_emails[1]["text_body"]


def test_invitation_email_requires_verified_actor_rate_limits_and_explicit_rotate_opt_in(
    client,
    auth_headers,
    session_factory,
    monkeypatch,
):
    from app.services import email as email_service

    sent_emails: list[dict] = []

    def capture_send_email(*, to_email, subject, text_body, html_body=None):
        sent_emails.append({"to_email": to_email, "subject": subject, "text_body": text_body})
        return email_service.EmailDeliveryResult(delivered=True, provider="console", message_id="rl-1")

    monkeypatch.setattr(email_service, "send_email", capture_send_email)
    monkeypatch.setattr(settings, "email_provider", "console")
    monkeypatch.setattr(settings, "frontend_base_url", "https://app.redline.test")
    monkeypatch.setattr(settings, "invitation_email_rate_limit_per_recipient", 3)

    proj = client.post("/api/v1/projects", json={"name": "Rate Limited Invites"}, headers=auth_headers)
    assert proj.status_code == 201
    project_id = proj.json()["data"]["id"]

    # 1. Unverified actor creates invitation -> invitation succeeds with link, email_sent=False.
    unverified_inv = client.post(
        f"/api/v1/projects/{project_id}/members",
        json={"user_email": "target@example.com", "role": "reviewer"},
        headers=auth_headers,
    )
    assert unverified_inv.status_code == 201
    assert unverified_inv.json()["data"]["invite_token"]
    assert unverified_inv.json()["data"]["email_sent"] is False
    assert sent_emails == []
    inv_id = unverified_inv.json()["data"]["invitation"]["id"]

    # Unverified actor opting in on rotate gets 409 without sending email or rotating token.
    unverified_rot = client.post(
        f"/api/v1/projects/{project_id}/invitations/{inv_id}/link",
        json={"send_email": True},
        headers=auth_headers,
    )
    assert unverified_rot.status_code == 409
    assert unverified_rot.json()["detail"] == "Invitation emails are not available for this account."
    assert sent_emails == []

    # 2. Verify actor -> rotate without opt-in sends nothing; rotate with send_email=True sends up to 3 emails.
    _mark_user_verified(session_factory)

    no_opt_in = client.post(
        f"/api/v1/projects/{project_id}/invitations/{inv_id}/link",
        headers=auth_headers,
    )
    assert no_opt_in.status_code == 200
    assert no_opt_in.json()["data"]["email_sent"] is False
    assert sent_emails == []

    for expected_count in (1, 2, 3):
        opt_in = client.post(
            f"/api/v1/projects/{project_id}/invitations/{inv_id}/link",
            json={"send_email": True},
            headers=auth_headers,
        )
        assert opt_in.status_code == 200
        assert opt_in.json()["data"]["email_sent"] is True
        assert len(sent_emails) == expected_count

    # 3. 4th opt-in rotate to same recipient hits 429 with Retry-After,
    #    and the rate-limit bucket uses invitation_email_rate_limit_window_seconds (not auth window).
    from sqlalchemy import select
    from app.models import AuthRateLimitBucket

    with session_factory() as session:
        invite_buckets = list(
            session.scalars(
                select(AuthRateLimitBucket).where(
                    AuthRateLimitBucket.bucket_key.like("invite-email:%")
                )
            )
        )
        assert len(invite_buckets) == 3
        for bucket in invite_buckets:
            assert (
                bucket.expires_at_epoch - bucket.window_start_epoch
                == settings.invitation_email_rate_limit_window_seconds
            )
            assert (
                bucket.expires_at_epoch - bucket.window_start_epoch
                != settings.auth_rate_limit_window_seconds
            )

    limited_rot = client.post(
        f"/api/v1/projects/{project_id}/invitations/{inv_id}/link",
        json={"send_email": True},
        headers=auth_headers,
    )
    assert limited_rot.status_code == 429
    assert int(limited_rot.headers["Retry-After"]) >= 1
    assert len(sent_emails) == 3

    # 4. Creating a new invitation for the rate-limited recipient still succeeds with email_sent=False.
    revoke = client.delete(
        f"/api/v1/projects/{project_id}/invitations/{inv_id}",
        headers=auth_headers,
    )
    assert revoke.status_code == 204
    recreate = client.post(
        f"/api/v1/projects/{project_id}/members",
        json={"user_email": "target@example.com", "role": "reviewer"},
        headers=auth_headers,
    )
    assert recreate.status_code == 201
    assert recreate.json()["data"]["invite_token"]
    assert recreate.json()["data"]["email_sent"] is False
    assert len(sent_emails) == 3

    # 5. Patching invitation_email_rate_limit_window_seconds controls the bucket TTL independently of auth window.
    monkeypatch.setattr(settings, "invitation_email_rate_limit_window_seconds", 45)
    inv_custom = client.post(
        f"/api/v1/projects/{project_id}/members",
        json={"user_email": "custom-window@example.com", "role": "reviewer"},
        headers=auth_headers,
    )
    assert inv_custom.status_code == 201
    assert inv_custom.json()["data"]["email_sent"] is True
    with session_factory() as session:
        refreshed_actor_bucket = session.scalar(
            select(AuthRateLimitBucket).where(
                AuthRateLimitBucket.bucket_key.like("invite-email:actor:%")
            )
        )
        assert refreshed_actor_bucket is not None
        assert (
            refreshed_actor_bucket.expires_at_epoch - refreshed_actor_bucket.window_start_epoch
            == 45
        )


def test_invitation_and_resend_email_calls_do_not_hold_open_db_transaction(
    client,
    auth_headers,
    session_factory,
    monkeypatch,
):
    from sqlalchemy.orm import Session
    from app.services import email as email_service

    _mark_user_verified(session_factory)

    open_tx_states: list[tuple[str, bool]] = []
    tracked_sessions: list[Session] = []
    original_init = Session.__init__

    def tracking_init(self, *args, **kwargs):
        original_init(self, *args, **kwargs)
        tracked_sessions.append(self)

    monkeypatch.setattr(Session, "__init__", tracking_init)

    def assert_no_open_tx(*, to_email, subject, text_body, html_body=None):
        any_in_tx = any(sess.in_transaction() for sess in tracked_sessions)
        open_tx_states.append((subject, any_in_tx))
        return email_service.EmailDeliveryResult(delivered=True, provider="console", message_id="tx-check")

    monkeypatch.setattr(email_service, "send_email", assert_no_open_tx)
    monkeypatch.setattr(settings, "email_provider", "console")
    monkeypatch.setattr(settings, "frontend_base_url", "https://app.redline.test")

    proj = client.post("/api/v1/projects", json={"name": "No Open Tx Project"}, headers=auth_headers)
    assert proj.status_code == 201
    project_id = proj.json()["data"]["id"]

    inv = client.post(
        f"/api/v1/projects/{project_id}/members",
        json={"user_email": "notx@example.com", "role": "reviewer"},
        headers=auth_headers,
    )
    assert inv.status_code == 201
    inv_id = inv.json()["data"]["invitation"]["id"]

    rot = client.post(
        f"/api/v1/projects/{project_id}/invitations/{inv_id}/link",
        json={"send_email": True},
        headers=auth_headers,
    )
    assert rot.status_code == 200

    # Also check /auth/resend-verification for an unverified user.
    reg = client.post(
        "/api/v1/auth/register",
        json={
            "email": "unverified-tx@example.com",
            "display_name": "NoTx User",
            "password": "Password123!",
        },
    )
    assert reg.status_code == 201
    csrf_tok = reg.json()["data"]["csrf_token"]
    resend = client.post(
        "/api/v1/auth/resend-verification",
        headers={"X-CSRF-Token": csrf_tok},
    )
    assert resend.status_code == 200

    assert len(open_tx_states) >= 3
    assert all(in_tx is False for _, in_tx in open_tx_states), f"DB transaction held open during email I/O: {open_tx_states}"


def test_smtp_and_resend_failure_warnings_log_email_hash_not_plaintext_address(
    monkeypatch,
    caplog,
):
    import logging
    import smtplib
    import httpx
    from app.services import auth as auth_service
    from app.services import email as email_service
    from app.services.email_utils import email_log_hash

    recipient = "private-recipient@corp.example"
    expected_hash = email_log_hash(recipient)
    assert auth_service._email_log_hash("  PRIVATE-RECIPIENT@CORP.EXAMPLE ") == expected_hash

    # 1. SMTP SMTPRecipientsRefused includes recipient in exception message; log & error must scrub message text.
    def refused_smtp(*args, **kwargs):
        raise smtplib.SMTPRecipientsRefused(
            {recipient: (550, f"5.1.1 {recipient}: User unknown".encode())}
        )

    monkeypatch.setattr(email_service.smtplib, "SMTP", refused_smtp)
    monkeypatch.setattr(settings, "email_provider", "smtp")
    monkeypatch.setattr(settings, "smtp_host", "smtp.example.com")
    monkeypatch.setattr(settings, "smtp_port", 587)
    monkeypatch.setattr(settings, "smtp_use_ssl", False)

    caplog.clear()
    with caplog.at_level(logging.WARNING):
        smtp_res = email_service.send_email(
            to_email=recipient,
            subject="Verify",
            text_body="Body",
        )
    assert smtp_res.delivered is False
    assert smtp_res.error == "SMTPRecipientsRefused (smtp_code=550)"
    assert recipient not in caplog.text
    assert "User unknown" not in caplog.text
    assert f"email_hash={expected_hash}" in caplog.text
    assert "SMTPRecipientsRefused (smtp_code=550)" in caplog.text

    # 2. SMTP generic OSError logs and returns class name only (no message text).
    def exploding_smtp(*args, **kwargs):
        raise OSError(f"Connection refused for {recipient} on secret-internal-relay")

    monkeypatch.setattr(email_service.smtplib, "SMTP", exploding_smtp)
    caplog.clear()
    with caplog.at_level(logging.WARNING):
        os_res = email_service.send_email(
            to_email=recipient,
            subject="Verify",
            text_body="Body",
        )
    assert os_res.delivered is False
    assert os_res.error == "OSError"
    assert recipient not in caplog.text
    assert "secret-internal-relay" not in caplog.text

    # 3. Resend HTTPStatusError logs and returns class name + http_status only (no message/address).
    def status_error_post(url, **kwargs):
        req = httpx.Request("POST", url)
        resp = httpx.Response(422, request=req, text=f"Invalid recipient {recipient}")
        raise httpx.HTTPStatusError(f"422 for {recipient}", request=req, response=resp)

    monkeypatch.setattr(email_service.httpx, "post", status_error_post)
    monkeypatch.setattr(settings, "email_provider", "resend")
    monkeypatch.setattr(settings, "resend_api_key", "re_test_key")

    caplog.clear()
    with caplog.at_level(logging.WARNING):
        resend_res = email_service.send_email(
            to_email=recipient,
            subject="Verify",
            text_body="Body",
        )
    assert resend_res.delivered is False
    assert resend_res.error == "HTTPStatusError (http_status=422)"
    assert recipient not in caplog.text
    assert "Invalid recipient" not in caplog.text
    assert f"email_hash={expected_hash}" in caplog.text
    assert "HTTPStatusError (http_status=422)" in caplog.text


def test_can_send_invite_emails_flag_and_disabled_provider_409_preserves_old_invite_token(
    client,
    auth_headers,
    session_factory,
    monkeypatch,
):
    # 1. With email_provider="disabled" (default in tests), can_send_invite_emails is False even when verified.
    me_unverified_disabled = client.get("/api/v1/auth/me", headers=auth_headers)
    assert me_unverified_disabled.status_code == 200
    assert me_unverified_disabled.json()["data"]["can_send_invite_emails"] is False

    # 2. With email_provider="console", unverified password user is still False; verified user becomes True.
    monkeypatch.setattr(settings, "email_provider", "console")
    me_unverified_enabled = client.get("/api/v1/auth/me", headers=auth_headers)
    assert me_unverified_enabled.status_code == 200
    assert me_unverified_enabled.json()["data"]["can_send_invite_emails"] is False

    _mark_user_verified(session_factory)
    me_verified_enabled = client.get("/api/v1/auth/me", headers=auth_headers)
    assert me_verified_enabled.status_code == 200
    assert me_verified_enabled.json()["data"]["can_send_invite_emails"] is True

    # Switching provider back to disabled turns can_send_invite_emails back to False.
    monkeypatch.setattr(settings, "email_provider", "disabled")
    me_verified_disabled = client.get("/api/v1/auth/me", headers=auth_headers)
    assert me_verified_disabled.status_code == 200
    assert me_verified_disabled.json()["data"]["can_send_invite_emails"] is False

    # 3. Rotate with send_email=True while provider is disabled returns 409 and preserves old invite token.
    proj = client.post("/api/v1/projects", json={"name": "Disabled Mail Project"}, headers=auth_headers)
    assert proj.status_code == 201
    project_id = proj.json()["data"]["id"]

    inv = client.post(
        f"/api/v1/projects/{project_id}/members",
        json={"user_email": "keep-token@example.com", "role": "reviewer"},
        headers=auth_headers,
    )
    assert inv.status_code == 201
    inv_id = inv.json()["data"]["invitation"]["id"]
    original_token = inv.json()["data"]["invite_token"]

    rot_disabled = client.post(
        f"/api/v1/projects/{project_id}/invitations/{inv_id}/link",
        json={"send_email": True},
        headers=auth_headers,
    )
    assert rot_disabled.status_code == 409
    assert rot_disabled.json()["detail"] == "Invitation emails are not available for this account."

    # Invitee registers (unverified local account) and accepts using the ORIGINAL invite token.
    invitee_reg = client.post(
        "/api/v1/auth/register",
        json={
            "email": "keep-token@example.com",
            "display_name": "Keep Token User",
            "password": "password123",
        },
    )
    assert invitee_reg.status_code == 201
    invitee_csrf = invitee_reg.json()["data"]["csrf_token"]
    accept = client.post(
        f"/api/v1/auth/project-invitations/{inv_id}/accept",
        headers={"X-CSRF-Token": invitee_csrf},
        json={"invite_token": original_token},
    )
    assert accept.status_code == 200
    assert accept.json()["data"]["member"]["project_id"] == project_id





