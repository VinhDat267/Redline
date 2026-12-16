def test_register_login_and_session_flow(client):
    register_response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "owner@example.com",
            "display_name": "Owner",
            "password": "redline123",
        },
    )
    assert register_response.status_code == 201
    register_payload = register_response.json()["data"]
    assert register_payload["user"]["email"] == "owner@example.com"
    assert "token" not in register_payload
    assert register_payload["csrf_token"]
    assert register_payload["pending_project_invitations"] == []
    set_cookie_header = register_response.headers["set-cookie"]
    assert "redline_session=" in set_cookie_header
    assert "HttpOnly" in set_cookie_header
    assert "SameSite=lax" in set_cookie_header

    me_response = client.get("/api/v1/auth/me")
    assert me_response.status_code == 200
    assert me_response.json()["data"]["display_name"] == "Owner"

    missing_csrf_response = client.patch("/api/v1/auth/me", json={"display_name": "No CSRF"})
    assert missing_csrf_response.status_code == 403
    assert missing_csrf_response.json()["detail"] == "Your session has expired. Please sign in again."

    csrf_profile_response = client.patch(
        "/api/v1/auth/me",
        headers={"X-CSRF-Token": register_payload["csrf_token"]},
        json={"display_name": "Owner Cookie"},
    )
    assert csrf_profile_response.status_code == 200
    assert csrf_profile_response.json()["data"]["display_name"] == "Owner Cookie"

    duplicate_response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "owner@example.com",
            "display_name": "Owner",
            "password": "redline123",
        },
    )
    assert duplicate_response.status_code == 409

    client.cookies.clear()
    unauthorized_projects = client.get("/api/v1/projects")
    assert unauthorized_projects.status_code == 401

    login_response = client.post(
        "/api/v1/auth/login",
        json={"email": "owner@example.com", "password": "redline123"},
    )
    assert login_response.status_code == 200
    assert login_response.json()["data"]["user"]["display_name"] == "Owner Cookie"
    assert "token" not in login_response.json()["data"]
    assert login_response.json()["data"]["csrf_token"]
    assert login_response.json()["data"]["pending_project_invitations"] == []


def test_logout_requires_csrf_and_clears_auth_cookie(client):
    register_response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "logout@example.com",
            "display_name": "Logout User",
            "password": "redline123",
        },
    )
    assert register_response.status_code == 201
    csrf_token = register_response.json()["data"]["csrf_token"]

    missing_csrf_response = client.post("/api/v1/auth/logout")
    assert missing_csrf_response.status_code == 403

    logout_response = client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf_token})
    assert logout_response.status_code == 204
    assert "redline_session=" in logout_response.headers["set-cookie"]
    assert "Max-Age=0" in logout_response.headers["set-cookie"]

    me_response = client.get("/api/v1/auth/me")
    assert me_response.status_code == 401


def test_logout_revokes_session_token_server_side(client):
    register_response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "logout-revoke@example.com",
            "display_name": "Logout Revoke",
            "password": "redline123",
        },
    )
    assert register_response.status_code == 201
    csrf_token = register_response.json()["data"]["csrf_token"]
    captured_token = client.cookies.get("redline_session")
    assert captured_token

    assert (
        client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {captured_token}"},
        ).status_code
        == 200
    )

    logout_response = client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf_token})
    assert logout_response.status_code == 204

    client.cookies.clear()
    revoked_bearer_response = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {captured_token}"},
    )
    assert revoked_bearer_response.status_code == 401

    revoked_cookie_response = client.get(
        "/api/v1/auth/me",
        headers={"Cookie": f"redline_session={captured_token}"},
    )
    assert revoked_cookie_response.status_code == 401

    relogin_response = client.post(
        "/api/v1/auth/login",
        json={"email": "logout-revoke@example.com", "password": "redline123"},
    )
    assert relogin_response.status_code == 200
    assert client.get("/api/v1/auth/me").status_code == 200


def test_malformed_bearer_token_returns_unauthorized(app):
    from fastapi.testclient import TestClient

    safe_client = TestClient(app, raise_server_exceptions=False)

    response = safe_client.get("/api/v1/auth/me", headers={"Authorization": "Bearer abc.a"})

    assert response.status_code == 401
    assert response.json()["detail"] == "Your session has expired. Please sign in again."


def test_password_change_revokes_existing_session_token(client):
    from app.core.security import create_access_token

    register_response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "revoke-token@example.com",
            "display_name": "Revoke Token",
            "password": "redline123",
        },
    )
    assert register_response.status_code == 201
    register_payload = register_response.json()["data"]
    original_token = create_access_token(register_payload["user"]["id"], token_version=0)

    password_response = client.post(
        "/api/v1/auth/me/password",
        headers={"Authorization": f"Bearer {original_token}"},
        json={"current_password": "redline123", "new_password": "newpass123"},
    )
    assert password_response.status_code == 200

    revoked_response = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {original_token}"},
    )

    assert revoked_response.status_code == 401
    assert revoked_response.json()["detail"] == "Your session has expired. Please sign in again."

    login_response = client.post(
        "/api/v1/auth/login",
        json={"email": "revoke-token@example.com", "password": "newpass123"},
    )
    assert login_response.status_code == 200

    assert client.get("/api/v1/auth/me").status_code == 200


def test_register_rejects_invalid_or_oversized_email(client):
    invalid_response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "not-an-email",
            "display_name": "Invalid Email",
            "password": "redline123",
        },
    )
    oversized_response = client.post(
        "/api/v1/auth/register",
        json={
            "email": f"{'a' * 250}@example.com",
            "display_name": "Oversized Email",
            "password": "redline123",
        },
    )

    assert invalid_response.status_code == 422
    assert oversized_response.status_code == 422


def test_register_rate_limits_by_ip_and_email(client, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "auth_register_rate_limit_max_attempts", 2, raising=False)
    monkeypatch.setattr(settings, "auth_rate_limit_window_seconds", 60, raising=False)

    for index in range(2):
        response = client.post(
            "/api/v1/auth/register",
            json={
                "email": f"register-limit-{index}@example.com",
                "display_name": "Register Limited",
                "password": "redline123",
            },
        )
        assert response.status_code == 201

    limited_response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "register-limit-3@example.com",
            "display_name": "Register Limited",
            "password": "redline123",
        },
    )

    assert limited_response.status_code == 429
    assert limited_response.headers["retry-after"].isdigit()
    assert limited_response.json()["detail"] == "Too many authentication attempts. Try again later."


def test_google_login_creates_google_only_user(client, monkeypatch):
    from app.services import auth as auth_service

    monkeypatch.setattr(
        auth_service,
        "verify_google_credential",
        lambda credential: {
            "sub": "google-sub-1",
            "email": "google-user@example.com",
            "email_verified": True,
            "name": "Google User",
        },
        raising=False,
    )

    response = client.post("/api/v1/auth/google", json={"credential": "valid-token"})

    assert response.status_code == 200
    payload = response.json()["data"]
    assert payload["user"]["email"] == "google-user@example.com"
    assert payload["user"]["display_name"] == "Google User"
    assert payload["user"]["has_password"] is False
    assert payload["user"]["google_linked"] is True

    password_response = client.post(
        "/api/v1/auth/login",
        json={"email": "google-user@example.com", "password": "redline123"},
    )
    assert password_response.status_code == 401


def test_google_login_rejects_oversized_credential(client):
    response = client.post("/api/v1/auth/google", json={"credential": "x" * 8193})

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "credential"]
    assert response.json()["detail"][0]["type"] == "string_too_long"


def test_google_credential_verification_has_requests_transport(monkeypatch):
    from app.core.config import settings
    from app.services import auth as auth_service
    from google.oauth2 import id_token

    observed = {}

    def fake_verify_oauth2_token(credential, request, audience, clock_skew_in_seconds=0):
        observed["credential"] = credential
        observed["request_type"] = type(request).__name__
        observed["request_obj"] = request
        observed["audience"] = audience
        observed["clock_skew_in_seconds"] = clock_skew_in_seconds
        return {
            "iss": "accounts.google.com",
            "sub": "google-sub-transport",
            "email": "transport@example.com",
            "email_verified": True,
        }

    monkeypatch.setattr(settings, "google_client_id", ' "client-id.apps.googleusercontent.com" ')
    monkeypatch.setattr(id_token, "verify_oauth2_token", fake_verify_oauth2_token)

    claims = auth_service.verify_google_credential("valid-token")
    first_request = observed["request_obj"]
    auth_service.verify_google_credential("valid-token-2")

    assert claims["sub"] == "google-sub-transport"
    assert observed["credential"] == "valid-token-2"
    assert observed["request_type"] == "Request"
    assert observed["request_obj"] is first_request
    assert observed["audience"] == "client-id.apps.googleusercontent.com"
    assert observed["clock_skew_in_seconds"] == 10


def test_google_credential_blank_client_id_returns_service_unavailable(monkeypatch):
    import pytest
    from fastapi import HTTPException

    from app.core.config import settings
    from app.services import auth as auth_service

    monkeypatch.setattr(settings, "google_client_id", "   ")
    with pytest.raises(HTTPException) as exc_info:
        auth_service.verify_google_credential("valid-token")

    assert exc_info.value.status_code == 503
    assert exc_info.value.detail == "Google login is not configured"


def test_google_credential_transport_error_returns_service_unavailable(monkeypatch):
    import pytest
    from fastapi import HTTPException

    from app.core.config import settings
    from app.services import auth as auth_service
    from google.auth import exceptions as google_auth_exceptions
    from google.oauth2 import id_token

    def fake_verify_oauth2_token(credential, request, audience, clock_skew_in_seconds=0):
        raise google_auth_exceptions.TransportError("Google cert fetch failed")

    monkeypatch.setattr(settings, "google_client_id", "client-id.apps.googleusercontent.com")
    monkeypatch.setattr(id_token, "verify_oauth2_token", fake_verify_oauth2_token)

    with pytest.raises(HTTPException) as exc_info:
        auth_service.verify_google_credential("valid-token")

    assert exc_info.value.status_code == 503
    assert exc_info.value.detail == "Google login is temporarily unavailable"


def test_google_credential_google_auth_error_returns_invalid_credential(monkeypatch, caplog):
    import logging
    import pytest
    from fastapi import HTTPException

    from app.core.config import settings
    from app.services import auth as auth_service
    from google.auth import exceptions as google_auth_exceptions
    from google.oauth2 import id_token

    def fake_verify_oauth2_token(credential, request, audience, clock_skew_in_seconds=0):
        raise google_auth_exceptions.GoogleAuthError("Wrong issuer")

    monkeypatch.setattr(settings, "google_client_id", "client-id.apps.googleusercontent.com")
    monkeypatch.setattr(id_token, "verify_oauth2_token", fake_verify_oauth2_token)

    with caplog.at_level(logging.WARNING), pytest.raises(HTTPException) as exc_info:
        auth_service.verify_google_credential("valid-token")

    assert exc_info.value.status_code == 401
    assert exc_info.value.detail == "Invalid Google credential"
    assert "reason=invalid_issuer" in caplog.text


def test_google_credential_logs_safe_diagnostic_reason_without_leaking_values(monkeypatch, caplog):
    import logging
    import pytest
    from fastapi import HTTPException

    from app.core.config import settings
    from app.services import auth as auth_service
    from google.oauth2 import id_token

    monkeypatch.setattr(settings, "google_client_id", "expected-client.apps.googleusercontent.com")

    def wrong_audience_verify(credential, request, audience, clock_skew_in_seconds=0):
        raise ValueError("Token has wrong audience secret-other-client-id")

    monkeypatch.setattr(id_token, "verify_oauth2_token", wrong_audience_verify)
    caplog.clear()
    with caplog.at_level(logging.WARNING), pytest.raises(HTTPException) as exc_info:
        auth_service.verify_google_credential("raw-jwt-should-not-log")
    assert exc_info.value.status_code == 401
    assert "reason=audience_mismatch" in caplog.text
    assert "secret-other-client-id" not in caplog.text
    assert "raw-jwt-should-not-log" not in caplog.text

    def clock_skew_verify(credential, request, audience, clock_skew_in_seconds=0):
        raise ValueError("Token used too early, 1700000010 < 1700000005")

    monkeypatch.setattr(id_token, "verify_oauth2_token", clock_skew_verify)
    caplog.clear()
    with caplog.at_level(logging.WARNING), pytest.raises(HTTPException) as exc_info:
        auth_service.verify_google_credential("raw-jwt-2")
    assert exc_info.value.status_code == 401
    assert "reason=token_timing" in caplog.text
    assert "1700000010" not in caplog.text


def test_google_login_links_existing_local_user_by_verified_email(client, session_factory, monkeypatch):
    from sqlalchemy import select

    from app.models import User
    from app.services import auth as auth_service

    register_response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "link-me@example.com",
            "display_name": "Local Name",
            "password": "redline123",
        },
    )
    assert register_response.status_code == 201

    with session_factory() as session:
        user = session.scalar(select(User).where(User.email == "link-me@example.com"))
        assert user is not None
        user.email_verified = True
        session.add(user)
        session.commit()

    monkeypatch.setattr(
        auth_service,
        "verify_google_credential",
        lambda credential: {
            "sub": "google-sub-link",
            "email": "link-me@example.com",
            "email_verified": True,
            "name": "Google Name",
        },
        raising=False,
    )

    response = client.post("/api/v1/auth/google", json={"credential": "valid-token"})

    assert response.status_code == 200
    payload = response.json()["data"]
    assert payload["user"]["display_name"] == "Local Name"
    assert payload["user"]["has_password"] is True
    assert payload["user"]["google_linked"] is True


def test_google_login_clears_pre_registered_unverified_password_and_revokes_tokens(client, monkeypatch):
    from app.services import auth as auth_service

    attacker_register = client.post(
        "/api/v1/auth/register",
        json={
            "email": "victim@example.com",
            "display_name": "Pre-Registered Attacker",
            "password": "attacker-password-123",
        },
    )
    assert attacker_register.status_code == 201
    attacker_token = client.cookies.get("redline_session")
    assert attacker_token
    client.cookies.clear()

    assert (
        client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {attacker_token}"},
        ).status_code
        == 200
    )

    monkeypatch.setattr(
        auth_service,
        "verify_google_credential",
        lambda credential: {
            "sub": "google-sub-victim",
            "email": "victim@example.com",
            "email_verified": True,
            "name": "Real Victim",
        },
        raising=False,
    )

    google_response = client.post("/api/v1/auth/google", json={"credential": "valid-token"})
    assert google_response.status_code == 200
    google_payload = google_response.json()["data"]
    assert google_payload["user"]["has_password"] is False
    assert google_payload["user"]["google_linked"] is True
    victim_token = client.cookies.get("redline_session")
    assert victim_token
    client.cookies.clear()

    assert (
        client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {attacker_token}"},
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": "victim@example.com", "password": "attacker-password-123"},
        ).status_code
        == 401
    )
    assert (
        client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {victim_token}"},
        ).status_code
        == 200
    )


def test_google_login_rejects_unverified_email(client, monkeypatch):
    from app.services import auth as auth_service

    monkeypatch.setattr(
        auth_service,
        "verify_google_credential",
        lambda credential: {
            "sub": "google-sub-unverified",
            "email": "unverified@example.com",
            "email_verified": False,
            "name": "Unverified User",
        },
        raising=False,
    )

    response = client.post("/api/v1/auth/google", json={"credential": "valid-token"})

    assert response.status_code == 401


def test_google_login_rejects_subject_mismatch(client, monkeypatch):
    from app.services import auth as auth_service

    monkeypatch.setattr(
        auth_service,
        "verify_google_credential",
        lambda credential: {
            "sub": "google-sub-original",
            "email": "linked@example.com",
            "email_verified": True,
            "name": "Linked User",
        },
        raising=False,
    )
    assert client.post("/api/v1/auth/google", json={"credential": "first"}).status_code == 200

    monkeypatch.setattr(
        auth_service,
        "verify_google_credential",
        lambda credential: {
            "sub": "google-sub-different",
            "email": "linked@example.com",
            "email_verified": True,
            "name": "Linked User",
        },
        raising=False,
    )

    response = client.post("/api/v1/auth/google", json={"credential": "second"})

    assert response.status_code == 409


def test_password_login_rate_limits_by_ip_and_email(client, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "auth_login_rate_limit_max_attempts", 2, raising=False)
    monkeypatch.setattr(settings, "auth_rate_limit_window_seconds", 60, raising=False)

    register_response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "rate-limit@example.com",
            "display_name": "Rate Limited",
            "password": "redline123",
        },
    )
    assert register_response.status_code == 201

    for _ in range(2):
        response = client.post(
            "/api/v1/auth/login",
            json={"email": "rate-limit@example.com", "password": "wrongpass123"},
        )
        assert response.status_code == 401

    limited_response = client.post(
        "/api/v1/auth/login",
        json={"email": "rate-limit@example.com", "password": "wrongpass123"},
    )

    assert limited_response.status_code == 429
    assert limited_response.headers["retry-after"].isdigit()
    assert limited_response.json()["detail"] == "Too many authentication attempts. Try again later."


def test_password_login_rate_limits_same_email_across_ips(app, monkeypatch):
    from fastapi.testclient import TestClient

    from app.core.config import settings

    monkeypatch.setattr(settings, "auth_login_rate_limit_max_attempts", 2, raising=False)
    monkeypatch.setattr(settings, "auth_rate_limit_window_seconds", 60, raising=False)

    first_client = TestClient(app, client=("198.51.100.10", 50000))
    second_client = TestClient(app, client=("198.51.100.11", 50000))
    third_client = TestClient(app, client=("198.51.100.12", 50000))

    register_response = first_client.post(
        "/api/v1/auth/register",
        json={
            "email": "email-bucket@example.com",
            "display_name": "Email Bucket",
            "password": "redline123",
        },
    )
    assert register_response.status_code == 201

    assert (
        first_client.post(
            "/api/v1/auth/login",
            json={"email": "email-bucket@example.com", "password": "wrongpass123"},
        ).status_code
        == 401
    )
    assert (
        second_client.post(
            "/api/v1/auth/login",
            json={"email": "email-bucket@example.com", "password": "wrongpass123"},
        ).status_code
        == 401
    )

    limited_response = third_client.post(
        "/api/v1/auth/login",
        json={"email": "email-bucket@example.com", "password": "wrongpass123"},
    )

    assert limited_response.status_code == 429


def test_password_login_rate_limits_same_ip_across_emails(client, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "auth_login_rate_limit_max_attempts", 2, raising=False)
    monkeypatch.setattr(settings, "auth_rate_limit_window_seconds", 60, raising=False)

    assert client.post(
        "/api/v1/auth/login",
        json={"email": "first-ip-bucket@example.com", "password": "wrongpass123"},
    ).status_code == 401
    assert client.post(
        "/api/v1/auth/login",
        json={"email": "second-ip-bucket@example.com", "password": "wrongpass123"},
    ).status_code == 401

    limited_response = client.post(
        "/api/v1/auth/login",
        json={"email": "third-ip-bucket@example.com", "password": "wrongpass123"},
    )

    assert limited_response.status_code == 429


def test_password_login_rate_limit_is_shared_across_database_sessions(session_factory, monkeypatch):
    import pytest
    from fastapi import HTTPException

    from app.core.config import settings
    from app.services.auth_rate_limit import enforce_password_login_rate_limit

    monkeypatch.setattr(settings, "auth_login_rate_limit_max_attempts", 2, raising=False)
    monkeypatch.setattr(settings, "auth_rate_limit_window_seconds", 60, raising=False)

    with session_factory() as first_session:
        enforce_password_login_rate_limit(first_session, "198.51.100.25", "shared-limit@example.com")
    with session_factory() as second_session:
        enforce_password_login_rate_limit(second_session, "198.51.100.26", "shared-limit@example.com")

    with session_factory() as third_session:
        with pytest.raises(HTTPException) as exc_info:
            enforce_password_login_rate_limit(third_session, "198.51.100.27", "shared-limit@example.com")

    assert exc_info.value.status_code == 429
    assert exc_info.value.headers["Retry-After"].isdigit()


def test_auth_rate_limit_email_buckets_do_not_store_plaintext_emails(session_factory, monkeypatch):
    from sqlalchemy import select

    from app.core.config import settings
    from app.models.auth_rate_limit_bucket import AuthRateLimitBucket
    from app.services.auth_rate_limit import (
        enforce_password_login_rate_limit,
        enforce_register_rate_limit,
    )

    monkeypatch.setattr(settings, "auth_secret", "test-secret-for-email-rate-limit-hmac", raising=False)
    sensitive_email = "Sensitive.User+Label@Example.com"
    normalized_email = "sensitive.user+label@example.com"

    with session_factory() as session:
        enforce_password_login_rate_limit(session, "198.51.100.30", sensitive_email)
        enforce_register_rate_limit(session, "198.51.100.31", sensitive_email)

        bucket_keys = session.scalars(
            select(AuthRateLimitBucket.bucket_key).order_by(AuthRateLimitBucket.bucket_key)
        ).all()

    assert all(sensitive_email not in key for key in bucket_keys)
    assert all(normalized_email not in key for key in bucket_keys)
    assert any(key.startswith("auth:login:email-hmac-sha256:") for key in bucket_keys)
    assert any(key.startswith("auth:register:email-hmac-sha256:") for key in bucket_keys)


def test_google_login_rate_limit_runs_before_token_verification(client, monkeypatch):
    from app.core.config import settings
    from app.services import auth as auth_service

    observed_credentials = []

    def fake_verify_google_credential(credential):
        observed_credentials.append(credential)
        return {
            "sub": "google-sub-rate-limit",
            "email": "google-rate-limit@example.com",
            "email_verified": True,
            "name": "Google Rate Limit",
        }

    monkeypatch.setattr(settings, "auth_google_rate_limit_max_attempts", 2, raising=False)
    monkeypatch.setattr(settings, "auth_rate_limit_window_seconds", 60, raising=False)
    monkeypatch.setattr(auth_service, "verify_google_credential", fake_verify_google_credential)

    assert client.post("/api/v1/auth/google", json={"credential": "token-1"}).status_code == 200
    assert client.post("/api/v1/auth/google", json={"credential": "token-2"}).status_code == 200

    limited_response = client.post("/api/v1/auth/google", json={"credential": "token-3"})

    assert limited_response.status_code == 429
    assert limited_response.headers["retry-after"].isdigit()
    assert observed_credentials == ["token-1", "token-2"]


def test_current_user_profile_update_and_password_change(client):
    register_response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "profile@example.com",
            "display_name": "Profile User",
            "password": "redline123",
        },
    )
    assert register_response.status_code == 201
    csrf_token = register_response.json()["data"]["csrf_token"]
    headers = {"X-CSRF-Token": csrf_token}

    profile_response = client.patch(
        "/api/v1/auth/me",
        headers=headers,
        json={"display_name": "Updated Profile"},
    )
    assert profile_response.status_code == 200
    assert profile_response.json()["data"]["display_name"] == "Updated Profile"

    wrong_password_response = client.post(
        "/api/v1/auth/me/password",
        headers=headers,
        json={"current_password": "wrongpass123", "new_password": "newpass123"},
    )
    assert wrong_password_response.status_code == 401

    password_response = client.post(
        "/api/v1/auth/me/password",
        headers=headers,
        json={"current_password": "redline123", "new_password": "newpass123"},
    )
    assert password_response.status_code == 200
    assert password_response.json()["data"]["csrf_token"]

    assert client.post(
        "/api/v1/auth/login",
        json={"email": "profile@example.com", "password": "redline123"},
    ).status_code == 401
    assert client.post(
        "/api/v1/auth/login",
        json={"email": "profile@example.com", "password": "newpass123"},
    ).status_code == 200


def test_password_change_rate_limits_current_password_attempts(client, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "auth_password_change_rate_limit_max_attempts", 2, raising=False)
    monkeypatch.setattr(settings, "auth_rate_limit_window_seconds", 60, raising=False)

    register_response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "password-change-limit@example.com",
            "display_name": "Password Change Limit",
            "password": "redline123",
        },
    )
    assert register_response.status_code == 201
    headers = {"X-CSRF-Token": register_response.json()["data"]["csrf_token"]}

    for index in range(2):
        response = client.post(
            "/api/v1/auth/me/password",
            headers=headers,
            json={"current_password": f"wrongpass12{index}", "new_password": "newpass123"},
        )
        assert response.status_code == 401

    limited_response = client.post(
        "/api/v1/auth/me/password",
        headers=headers,
        json={"current_password": "wrongpass999", "new_password": "newpass123"},
    )

    assert limited_response.status_code == 429
    assert limited_response.headers["retry-after"].isdigit()
    assert limited_response.json()["detail"] == "Too many authentication attempts. Try again later."


def test_password_change_rejects_google_only_account(client, monkeypatch):
    from app.services import auth as auth_service

    monkeypatch.setattr(
        auth_service,
        "verify_google_credential",
        lambda credential: {
            "sub": "google-sub-passwordless",
            "email": "passwordless@example.com",
            "email_verified": True,
            "name": "Passwordless User",
        },
        raising=False,
    )
    login_response = client.post("/api/v1/auth/google", json={"credential": "valid-token"})
    assert login_response.status_code == 200
    csrf_token = login_response.json()["data"]["csrf_token"]

    response = client.post(
        "/api/v1/auth/me/password",
        headers={"X-CSRF-Token": csrf_token},
        json={"current_password": "redline123", "new_password": "newpass123"},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Password sign-in is not enabled for this account"


def test_google_login_surfaces_pending_project_invitations_until_acceptance(client, auth_headers, monkeypatch):
    from app.services import auth as auth_service

    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Invited Project", "description": "Invitation acceptance flow"},
        headers=auth_headers,
    )
    assert project_response.status_code == 201
    project_id = project_response.json()["data"]["id"]

    invite_response = client.post(
        f"/api/v1/projects/{project_id}/members",
        json={
            "user_email": "invitee@example.com",
            "user_display_name": "Invitee",
            "role": "reviewer",
        },
        headers=auth_headers,
    )
    assert invite_response.status_code == 201
    invitation_id = invite_response.json()["data"]["invitation"]["id"]

    monkeypatch.setattr(
        auth_service,
        "verify_google_credential",
        lambda credential: {
            "sub": "google-sub-invitee",
            "email": "invitee@example.com",
            "email_verified": True,
            "name": "Invitee",
        },
        raising=False,
    )

    login_response = client.post("/api/v1/auth/google", json={"credential": "valid-token"})
    assert login_response.status_code == 200
    login_payload = login_response.json()["data"]
    assert len(login_payload["pending_project_invitations"]) == 1
    assert login_payload["pending_project_invitations"][0]["id"] == invitation_id

    accept_response = client.post(
        f"/api/v1/auth/project-invitations/{invitation_id}/accept",
        headers={"X-CSRF-Token": login_payload["csrf_token"]},
    )
    assert accept_response.status_code == 200
    acceptance_payload = accept_response.json()["data"]
    assert acceptance_payload["member"]["project_id"] == project_id
    assert acceptance_payload["member"]["role"] == "reviewer"
    assert acceptance_payload["pending_project_invitations"] == []

    project_list_response = client.get("/api/v1/projects")
    assert project_list_response.status_code == 200
    assert [project["id"] for project in project_list_response.json()["data"]] == [project_id]


def test_unverified_registration_cannot_enumerate_or_hijack_invitation_without_token(client, auth_headers):
    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Confidential Deal", "description": "Invite token gate"},
        headers=auth_headers,
    )
    assert project_response.status_code == 201
    project_id = project_response.json()["data"]["id"]

    invite_response = client.post(
        f"/api/v1/projects/{project_id}/members",
        json={
            "user_email": "target-invitee@example.com",
            "user_display_name": "Target Invitee",
            "role": "reviewer",
        },
        headers=auth_headers,
    )
    assert invite_response.status_code == 201
    invitation_id = invite_response.json()["data"]["invitation"]["id"]

    register_response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "target-invitee@example.com",
            "display_name": "Attacker",
            "password": "redline123",
        },
    )
    assert register_response.status_code == 201
    register_payload = register_response.json()["data"]
    assert register_payload["pending_project_invitations"] == []

    my_invitations_response = client.get("/api/v1/auth/my-invitations")
    assert my_invitations_response.status_code == 200
    assert my_invitations_response.json()["data"] == []

    accept_without_token = client.post(
        f"/api/v1/auth/project-invitations/{invitation_id}/accept",
        headers={"X-CSRF-Token": register_payload["csrf_token"]},
    )
    assert accept_without_token.status_code == 404

    accept_with_wrong_token = client.post(
        f"/api/v1/auth/project-invitations/{invitation_id}/accept",
        headers={"X-CSRF-Token": register_payload["csrf_token"]},
        json={"invite_token": "not-the-real-token"},
    )
    assert accept_with_wrong_token.status_code == 404

    client.cookies.clear()
    login_response = client.post(
        "/api/v1/auth/login",
        json={"email": "target-invitee@example.com", "password": "redline123"},
    )
    assert login_response.status_code == 200
    assert login_response.json()["data"]["pending_project_invitations"] == []
    assert client.get("/api/v1/projects").json()["data"] == []


def test_local_password_account_can_claim_pending_project_invitation_by_email(client, auth_headers):
    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Protected Invitation", "description": "Invitation verification"},
        headers=auth_headers,
    )
    assert project_response.status_code == 201
    project_id = project_response.json()["data"]["id"]

    second_project_response = client.post(
        "/api/v1/projects",
        json={"name": "Second Secret Project", "description": "Must stay hidden after accepting first invite"},
        headers=auth_headers,
    )
    assert second_project_response.status_code == 201
    second_project_id = second_project_response.json()["data"]["id"]

    invite_response = client.post(
        f"/api/v1/projects/{project_id}/members",
        json={
            "user_email": "unverified-invitee@example.com",
            "user_display_name": "Unverified Invitee",
            "role": "reviewer",
        },
        headers=auth_headers,
    )
    assert invite_response.status_code == 201
    invite_data = invite_response.json()["data"]
    invitation_id = invite_data["invitation"]["id"]
    invite_token = invite_data["invite_token"]
    assert invite_token

    second_invite_response = client.post(
        f"/api/v1/projects/{second_project_id}/members",
        json={
            "user_email": "unverified-invitee@example.com",
            "user_display_name": "Unverified Invitee",
            "role": "reviewer",
        },
        headers=auth_headers,
    )
    assert second_invite_response.status_code == 201

    register_response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "unverified-invitee@example.com",
            "display_name": "Unverified Invitee",
            "password": "redline123",
        },
    )
    assert register_response.status_code == 201
    register_payload = register_response.json()["data"]
    assert register_payload["pending_project_invitations"] == []

    accept_response = client.post(
        f"/api/v1/auth/project-invitations/{invitation_id}/accept",
        headers={"X-CSRF-Token": register_payload["csrf_token"]},
        json={"invite_token": invite_token},
    )

    assert accept_response.status_code == 200
    acceptance_payload = accept_response.json()["data"]
    assert acceptance_payload["member"]["project_id"] == project_id
    assert acceptance_payload["pending_project_invitations"] == []

    project_list_response = client.get("/api/v1/projects")
    assert project_list_response.status_code == 200
    assert [project["id"] for project in project_list_response.json()["data"]] == [project_id]


def test_demo_seed_creates_live_workspace_data(client, auth_headers):
    first_seed_response = client.post("/api/v1/demo/seed", headers=auth_headers)
    assert first_seed_response.status_code == 200
    first_seed_payload = first_seed_response.json()["data"]

    project_id = first_seed_payload["project"]["id"]
    assert first_seed_payload["documents_seeded"] >= 1
    assert first_seed_payload["versions_seeded"] >= 2

    project_list_response = client.get("/api/v1/projects", headers=auth_headers)
    assert project_list_response.status_code == 200
    assert len(project_list_response.json()["data"]) == 1

    documents_response = client.get(f"/api/v1/projects/{project_id}/documents", headers=auth_headers)
    assert documents_response.status_code == 200
    documents = documents_response.json()["data"]
    assert len(documents) >= 1
    assert first_seed_payload["project"]["document_count"] == len(documents)

    versions_response = client.get(
        f"/api/v1/documents/{documents[0]['id']}/versions",
        headers=auth_headers,
    )
    assert versions_response.status_code == 200
    assert len(versions_response.json()["data"]) >= 2

    second_seed_response = client.post("/api/v1/demo/seed", headers=auth_headers)
    assert second_seed_response.status_code == 200

    project_list_after_second_seed = client.get("/api/v1/projects", headers=auth_headers)
    assert project_list_after_second_seed.status_code == 200
    assert len(project_list_after_second_seed.json()["data"]) == 1


def test_demo_seed_creates_user_scoped_workspace_without_cross_tenant_access(client, auth_headers, register_user):
    first_seed_response = client.post("/api/v1/demo/seed", headers=auth_headers)
    assert first_seed_response.status_code == 200
    first_project_id = first_seed_response.json()["data"]["project"]["id"]

    outsider = register_user(email="demo-outsider@example.com", display_name="Demo Outsider")
    outsider_before_seed = client.get(
        f"/api/v1/projects/{first_project_id}/documents",
        headers=outsider["headers"],
    )
    assert outsider_before_seed.status_code == 404

    outsider_seed_response = client.post("/api/v1/demo/seed", headers=outsider["headers"])
    assert outsider_seed_response.status_code == 200
    outsider_project_id = outsider_seed_response.json()["data"]["project"]["id"]

    assert outsider_project_id != first_project_id
    outsider_after_seed = client.get(
        f"/api/v1/projects/{first_project_id}/documents",
        headers=outsider["headers"],
    )
    assert outsider_after_seed.status_code == 404
    outsider_own_documents = client.get(
        f"/api/v1/projects/{outsider_project_id}/documents",
        headers=outsider["headers"],
    )
    assert outsider_own_documents.status_code == 200


def test_demo_seed_does_not_reset_existing_demo_account_password(client, auth_headers):
    register_response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "vinh@example.com",
            "display_name": "Real Vinh",
            "password": "privatepass123",
        },
    )
    assert register_response.status_code == 201
    client.cookies.clear()

    assert client.post(
        "/api/v1/auth/login",
        json={"email": "vinh@example.com", "password": "privatepass123"},
    ).status_code == 200
    client.cookies.clear()
    assert client.post(
        "/api/v1/auth/login",
        json={"email": "vinh@example.com", "password": "redline123"},
    ).status_code == 401
    client.cookies.clear()

    seed_response = client.post("/api/v1/demo/seed", headers=auth_headers)
    assert seed_response.status_code == 200

    assert client.post(
        "/api/v1/auth/login",
        json={"email": "vinh@example.com", "password": "privatepass123"},
    ).status_code == 200
    client.cookies.clear()
    assert client.post(
        "/api/v1/auth/login",
        json={"email": "vinh@example.com", "password": "redline123"},
    ).status_code == 401


def test_decline_missing_project_invitation_returns_not_found(client, auth_headers):
    response = client.post("/api/v1/auth/project-invitations/999999/decline", headers=auth_headers)

    assert response.status_code == 404
    assert response.json()["detail"] == "Project invitation not found"


def test_unverified_user_cannot_decline_invitation_without_valid_token(client, auth_headers, session_factory):
    from app.models import ProjectInvitation

    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Decline Guard Project", "description": "Decline token validation"},
        headers=auth_headers,
    )
    assert project_response.status_code == 201
    project_id = project_response.json()["data"]["id"]

    first_invite = client.post(
        f"/api/v1/projects/{project_id}/members",
        json={"user_email": "decline-target@example.com", "role": "reviewer"},
        headers=auth_headers,
    )
    assert first_invite.status_code == 201
    invitation_id = first_invite.json()["data"]["invitation"]["id"]
    invite_token = first_invite.json()["data"]["invite_token"]
    assert invite_token

    register_response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "decline-target@example.com",
            "display_name": "Attacker",
            "password": "redline123",
        },
    )
    assert register_response.status_code == 201
    csrf_headers = {"X-CSRF-Token": register_response.json()["data"]["csrf_token"]}

    assert (
        client.post(
            f"/api/v1/auth/project-invitations/{invitation_id}/decline",
            headers=csrf_headers,
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/auth/project-invitations/{invitation_id}/decline",
            headers=csrf_headers,
            json={"invite_token": "wrong-token"},
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/projects/{project_id}/invitations/{invitation_id}/decline",
            headers=csrf_headers,
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/projects/{project_id}/invitations/{invitation_id}/decline",
            headers=csrf_headers,
            json={"invite_token": "wrong-token"},
        ).status_code
        == 404
    )

    with session_factory() as session:
        invitation = session.get(ProjectInvitation, invitation_id)
        assert invitation is not None
        assert invitation.status == "pending"
        assert invitation.invite_token_hash is not None

    decline_with_token = client.post(
        f"/api/v1/auth/project-invitations/{invitation_id}/decline",
        headers=csrf_headers,
        json={"invite_token": invite_token},
    )
    assert decline_with_token.status_code == 200
    assert decline_with_token.json()["data"]["pending_project_invitations"] == []

    with session_factory() as session:
        invitation = session.get(ProjectInvitation, invitation_id)
        assert invitation is not None
        assert invitation.status == "declined"
        assert invitation.invite_token_hash is None

    assert (
        client.post(
            f"/api/v1/auth/project-invitations/{invitation_id}/accept",
            headers=csrf_headers,
            json={"invite_token": invite_token},
        ).status_code
        == 404
    )

    second_project = client.post(
        "/api/v1/projects",
        json={"name": "Second Decline Project", "description": "Project route decline with token"},
        headers=auth_headers,
    )
    assert second_project.status_code == 201
    second_project_id = second_project.json()["data"]["id"]

    second_invite = client.post(
        f"/api/v1/projects/{second_project_id}/members",
        json={"user_email": "decline-target@example.com", "role": "reviewer"},
        headers=auth_headers,
    )
    assert second_invite.status_code == 201
    second_invitation_id = second_invite.json()["data"]["invitation"]["id"]
    second_invite_token = second_invite.json()["data"]["invite_token"]

    project_decline_with_token = client.post(
        f"/api/v1/projects/{second_project_id}/invitations/{second_invitation_id}/decline",
        headers=csrf_headers,
        json={"invite_token": second_invite_token},
    )
    assert project_decline_with_token.status_code == 204

    with session_factory() as session:
        second_inv_row = session.get(ProjectInvitation, second_invitation_id)
        assert second_inv_row is not None
        assert second_inv_row.status == "declined"
        assert second_inv_row.invite_token_hash is None


def test_verified_user_can_decline_invitation_without_token_on_both_routes(
    client,
    auth_headers,
    monkeypatch,
):
    from app.services import auth as auth_service

    first_project = client.post(
        "/api/v1/projects",
        json={"name": "Verified Decline One", "description": "Auth route decline"},
        headers=auth_headers,
    )
    second_project = client.post(
        "/api/v1/projects",
        json={"name": "Verified Decline Two", "description": "Project route decline"},
        headers=auth_headers,
    )
    assert first_project.status_code == 201
    assert second_project.status_code == 201
    first_project_id = first_project.json()["data"]["id"]
    second_project_id = second_project.json()["data"]["id"]

    first_invite = client.post(
        f"/api/v1/projects/{first_project_id}/members",
        json={"user_email": "verified-decliner@example.com", "role": "reviewer"},
        headers=auth_headers,
    )
    second_invite = client.post(
        f"/api/v1/projects/{second_project_id}/members",
        json={"user_email": "verified-decliner@example.com", "role": "reviewer"},
        headers=auth_headers,
    )
    assert first_invite.status_code == 201
    assert second_invite.status_code == 201
    first_invitation_id = first_invite.json()["data"]["invitation"]["id"]
    second_invitation_id = second_invite.json()["data"]["invitation"]["id"]

    monkeypatch.setattr(
        auth_service,
        "verify_google_credential",
        lambda credential: {
            "sub": "google-sub-verified-decliner",
            "email": "verified-decliner@example.com",
            "email_verified": True,
            "name": "Verified Decliner",
        },
        raising=False,
    )
    login_response = client.post("/api/v1/auth/google", json={"credential": "valid-token"})
    assert login_response.status_code == 200
    csrf_headers = {"X-CSRF-Token": login_response.json()["data"]["csrf_token"]}

    auth_decline = client.post(
        f"/api/v1/auth/project-invitations/{first_invitation_id}/decline",
        headers=csrf_headers,
    )
    assert auth_decline.status_code == 200
    assert [inv["id"] for inv in auth_decline.json()["data"]["pending_project_invitations"]] == [
        second_invitation_id
    ]

    project_decline = client.post(
        f"/api/v1/projects/{second_project_id}/invitations/{second_invitation_id}/decline",
        headers=csrf_headers,
    )
    assert project_decline.status_code == 204
    assert client.get("/api/v1/auth/my-invitations").json()["data"] == []


def test_auth_routes_allow_localhost_cors_preflight(client):
    response = client.options(
        "/api/v1/auth/register",
        headers={
            "Origin": "http://127.0.0.1:4183",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://127.0.0.1:4183"


def test_auth_routes_allow_ipv6_localhost_cors_preflight(client):
    response = client.options(
        "/api/v1/auth/google",
        headers={
            "Origin": "http://[::1]:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://[::1]:5173"


def test_auth_routes_allow_configured_deployed_frontend_cors_preflight(session_factory, monkeypatch):
    from fastapi.testclient import TestClient

    from app.core.config import settings
    from app.main import create_app

    monkeypatch.setattr(settings, "cors_origins", ("https://redline-production.vercel.app",), raising=False)
    monkeypatch.setattr(settings, "cors_origin_regex", None, raising=False)

    deployed_app = create_app(session_factory=session_factory, start_ai_worker=False)
    deployed_client = TestClient(deployed_app)

    response = deployed_client.options(
        "/api/v1/auth/google",
        headers={
            "Origin": "https://redline-production.vercel.app",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,x-csrf-token",
        },
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "https://redline-production.vercel.app"


def test_auth_routes_reject_shared_hosting_platform_cors_preflight(client):
    for origin in (
        "https://attacker.vercel.app",
        "https://attacker.herokuapp.com",
        "https://attacker.tech",
    ):
        response = client.options(
            "/api/v1/auth/google",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type,x-csrf-token",
            },
        )

        assert response.status_code == 400
        assert "access-control-allow-origin" not in response.headers


def test_register_rejects_whitespace_only_display_name_and_password(client):
    for bad_display_name in ("   ", "\t\n  "):
        resp = client.post(
            "/api/v1/auth/register",
            json={
                "email": "blank-name@example.com",
                "display_name": bad_display_name,
                "password": "validpassword123",
            },
        )
        assert resp.status_code == 422

    for bad_password in ("        ", " \t\n\r    "):
        resp = client.post(
            "/api/v1/auth/register",
            json={
                "email": "blank-pass@example.com",
                "display_name": "Valid User",
                "password": bad_password,
            },
        )
        assert resp.status_code == 422

    valid_resp = client.post(
        "/api/v1/auth/register",
        json={
            "email": "blank-name@example.com",
            "display_name": "  Trimmed Name  ",
            "password": "validpassword123",
        },
    )
    assert valid_resp.status_code == 201
    assert valid_resp.json()["data"]["user"]["display_name"] == "Trimmed Name"


def test_google_login_reports_password_removed_flag_accurately(client, session_factory, monkeypatch):
    from sqlalchemy import select

    from app.models import User
    from app.services import auth as auth_service

    # 1. New Google-only user -> password_removed is False
    monkeypatch.setattr(
        auth_service,
        "verify_google_credential",
        lambda credential: {
            "sub": "google-sub-fresh-flag",
            "email": "fresh-google-flag@example.com",
            "email_verified": True,
            "name": "Fresh Google",
        },
        raising=False,
    )
    fresh_response = client.post("/api/v1/auth/google", json={"credential": "fresh-token"})
    assert fresh_response.status_code == 200
    assert fresh_response.json()["data"]["password_removed"] is False
    client.cookies.clear()

    # 2. Existing verified local user -> password kept, password_removed is False
    verified_register = client.post(
        "/api/v1/auth/register",
        json={
            "email": "verified-flag@example.com",
            "display_name": "Verified Local",
            "password": "redline123",
        },
    )
    assert verified_register.status_code == 201
    client.cookies.clear()
    with session_factory() as session:
        user = session.scalar(select(User).where(User.email == "verified-flag@example.com"))
        assert user is not None
        user.email_verified = True
        session.commit()

    monkeypatch.setattr(
        auth_service,
        "verify_google_credential",
        lambda credential: {
            "sub": "google-sub-verified-flag",
            "email": "verified-flag@example.com",
            "email_verified": True,
            "name": "Verified Google",
        },
        raising=False,
    )
    verified_google = client.post("/api/v1/auth/google", json={"credential": "verified-token"})
    assert verified_google.status_code == 200
    verified_payload = verified_google.json()["data"]
    assert verified_payload["password_removed"] is False
    assert verified_payload["user"]["has_password"] is True
    client.cookies.clear()

    # 3. Existing unverified local user with password -> removed on first Google login only
    unverified_register = client.post(
        "/api/v1/auth/register",
        json={
            "email": "unverified-flag@example.com",
            "display_name": "Unverified Local",
            "password": "attacker-password-123",
        },
    )
    assert unverified_register.status_code == 201
    client.cookies.clear()

    monkeypatch.setattr(
        auth_service,
        "verify_google_credential",
        lambda credential: {
            "sub": "google-sub-unverified-flag",
            "email": "unverified-flag@example.com",
            "email_verified": True,
            "name": "Real Owner",
        },
        raising=False,
    )
    first_google = client.post("/api/v1/auth/google", json={"credential": "owner-token-1"})
    assert first_google.status_code == 200
    first_payload = first_google.json()["data"]
    assert first_payload["password_removed"] is True
    assert first_payload["user"]["has_password"] is False
    assert first_payload["user"]["google_linked"] is True
    client.cookies.clear()

    second_google = client.post("/api/v1/auth/google", json={"credential": "owner-token-2"})
    assert second_google.status_code == 200
    assert second_google.json()["data"]["password_removed"] is False


def test_set_password_succeeds_for_google_linked_passwordless_user_and_revokes_old_tokens(client, monkeypatch):
    from app.services import auth as auth_service

    monkeypatch.setattr(
        auth_service,
        "verify_google_credential",
        lambda credential: {
            "sub": "google-sub-set-password",
            "email": "google-set-pw@example.com",
            "email_verified": True,
            "name": "Google Set Password",
        },
        raising=False,
    )
    google_response = client.post("/api/v1/auth/google", json={"credential": "valid-token"})
    assert google_response.status_code == 200
    google_payload = google_response.json()["data"]
    assert google_payload["user"]["has_password"] is False
    assert google_payload["user"]["google_linked"] is True

    old_csrf = google_payload["csrf_token"]
    old_cookie_token = client.cookies.get("redline_session")
    assert old_cookie_token

    missing_csrf = client.post(
        "/api/v1/auth/me/password/set",
        json={"new_password": "new-secure-password-123"},
    )
    assert missing_csrf.status_code == 403

    set_response = client.post(
        "/api/v1/auth/me/password/set",
        headers={"X-CSRF-Token": old_csrf},
        json={"new_password": "new-secure-password-123"},
    )
    assert set_response.status_code == 200
    set_payload = set_response.json()["data"]
    assert set_payload["user"]["has_password"] is True
    assert set_payload["user"]["google_linked"] is True
    assert set_payload["csrf_token"]
    assert set_payload["csrf_token"] != old_csrf
    assert "redline_session=" in set_response.headers["set-cookie"]

    # Newly issued cookie + rotated CSRF token work immediately
    profile_update = client.patch(
        "/api/v1/auth/me",
        headers={"X-CSRF-Token": set_payload["csrf_token"]},
        json={"display_name": "Updated Google User"},
    )
    assert profile_update.status_code == 200
    assert profile_update.json()["data"]["display_name"] == "Updated Google User"

    # Old token is revoked
    client.cookies.clear()
    revoked_bearer = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {old_cookie_token}"},
    )
    assert revoked_bearer.status_code == 401

    # Can now sign in with the newly set password
    login_response = client.post(
        "/api/v1/auth/login",
        json={"email": "google-set-pw@example.com", "password": "new-secure-password-123"},
    )
    assert login_response.status_code == 200
    assert login_response.json()["data"]["user"]["has_password"] is True


def test_set_password_rejects_invalid_account_states_and_invalid_passwords(client, session_factory, monkeypatch):
    from app.core.security import create_access_token
    from app.models import User
    from app.services import auth as auth_service

    # 1. Local account that already has a password -> 400
    register_response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "already-has-pw@example.com",
            "display_name": "Has Password",
            "password": "existing-password-123",
        },
    )
    assert register_response.status_code == 201
    local_csrf = register_response.json()["data"]["csrf_token"]

    already_set_response = client.post(
        "/api/v1/auth/me/password/set",
        headers={"X-CSRF-Token": local_csrf},
        json={"new_password": "another-password-123"},
    )
    assert already_set_response.status_code == 400
    assert already_set_response.json()["detail"] == "A password is already set for this account"
    client.cookies.clear()

    # 2. Passwordless account without Google link -> 400
    with session_factory() as session:
        unlinked_user = User(
            email="no-google-no-pw@example.com",
            display_name="Unlinked User",
            password_hash=None,
            google_sub=None,
            email_verified=False,
            is_active=True,
        )
        session.add(unlinked_user)
        session.commit()
        session.refresh(unlinked_user)
        unlinked_token = create_access_token(unlinked_user.id, token_version=0)

    unlinked_response = client.post(
        "/api/v1/auth/me/password/set",
        headers={"Authorization": f"Bearer {unlinked_token}"},
        json={"new_password": "valid-password-123"},
    )
    assert unlinked_response.status_code == 400
    assert unlinked_response.json()["detail"] == "Password setup is only available for Google-linked accounts"

    # 3. Google-linked passwordless user sending invalid passwords -> 422
    monkeypatch.setattr(
        auth_service,
        "verify_google_credential",
        lambda credential: {
            "sub": "google-sub-validation",
            "email": "google-pw-val@example.com",
            "email_verified": True,
            "name": "Validation User",
        },
        raising=False,
    )
    google_login = client.post("/api/v1/auth/google", json={"credential": "val-token"})
    assert google_login.status_code == 200
    google_csrf = google_login.json()["data"]["csrf_token"]

    for bad_password in ("        ", "short", "a" * 129):
        bad_response = client.post(
            "/api/v1/auth/me/password/set",
            headers={"X-CSRF-Token": google_csrf},
            json={"new_password": bad_password},
        )
        assert bad_response.status_code == 422, f"Expected 422 for {bad_password!r}, got {bad_response.status_code}"

    # 4. Once password is set on Google-linked account, a second call is rejected with 400
    first_set = client.post(
        "/api/v1/auth/me/password/set",
        headers={"X-CSRF-Token": google_csrf},
        json={"new_password": "first-valid-password"},
    )
    assert first_set.status_code == 200
    rotated_csrf = first_set.json()["data"]["csrf_token"]

    second_set = client.post(
        "/api/v1/auth/me/password/set",
        headers={"X-CSRF-Token": rotated_csrf},
        json={"new_password": "second-valid-password"},
    )
    assert second_set.status_code == 400
    assert second_set.json()["detail"] == "A password is already set for this account"


def test_set_password_enforces_rate_limit(client, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "auth_password_change_rate_limit_max_attempts", 2, raising=False)
    monkeypatch.setattr(settings, "auth_rate_limit_window_seconds", 60, raising=False)

    register_response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "set-pw-rate-limit@example.com",
            "display_name": "Rate Limit User",
            "password": "existing-password-123",
        },
    )
    assert register_response.status_code == 201
    headers = {"X-CSRF-Token": register_response.json()["data"]["csrf_token"]}

    for _ in range(2):
        response = client.post(
            "/api/v1/auth/me/password/set",
            headers=headers,
            json={"new_password": "attempt-password-123"},
        )
        assert response.status_code == 400

    limited = client.post(
        "/api/v1/auth/me/password/set",
        headers=headers,
        json={"new_password": "attempt-password-123"},
    )
    assert limited.status_code == 429
    assert limited.headers["retry-after"].isdigit()
    assert limited.json()["detail"] == "Too many authentication attempts. Try again later."


def test_failed_login_logs_warning_with_email_hash_and_redacts_secrets(client, caplog):
    import hashlib
    import logging

    raw_email = "Audit.Secret+Tag@Example.com"
    normalized_email = "audit.secret+tag@example.com"
    expected_hash = hashlib.sha256(normalized_email.encode("utf-8")).hexdigest()[:12]
    real_password = "RealPassword123!"
    wrong_password = "WrongPassword999!"

    register_response = client.post(
        "/api/v1/auth/register",
        json={
            "email": raw_email,
            "display_name": "Audit Secret User",
            "password": real_password,
        },
    )
    assert register_response.status_code == 201
    client.cookies.clear()

    caplog.clear()
    with caplog.at_level(logging.INFO, logger="app"):
        failed_response = client.post(
            "/api/v1/auth/login",
            json={"email": f"  {raw_email}  ", "password": wrong_password},
        )

    assert failed_response.status_code == 401
    warning_messages = [
        record.getMessage()
        for record in caplog.records
        if record.levelno == logging.WARNING
    ]
    assert any(expected_hash in message for message in warning_messages), (
        f"Expected warning containing email hash {expected_hash}, got: {warning_messages}"
    )
    assert raw_email not in caplog.text
    assert normalized_email not in caplog.text
    assert real_password not in caplog.text
    assert wrong_password not in caplog.text


def test_auth_events_log_info_for_login_logout_google_link_password_removal_change_and_set(
    client, monkeypatch, caplog
):
    import logging

    from app.services import auth as auth_service

    raw_email = "Lifecycle.Audit@Example.com"
    normalized_email = "lifecycle.audit@example.com"
    initial_password = "InitialPassword123!"
    changed_password = "ChangedPassword456!"
    set_password_value = "NewlySetPassword789!"
    google_credential = "sensitive-google-id-token-xyz"

    register_response = client.post(
        "/api/v1/auth/register",
        json={
            "email": raw_email,
            "display_name": "Lifecycle User",
            "password": initial_password,
        },
    )
    assert register_response.status_code == 201
    user_id = register_response.json()["data"]["user"]["id"]
    client.cookies.clear()

    # 1. Successful password login
    caplog.clear()
    with caplog.at_level(logging.INFO, logger="app"):
        login_response = client.post(
            "/api/v1/auth/login",
            json={"email": raw_email, "password": initial_password},
        )
    assert login_response.status_code == 200
    csrf_token = login_response.json()["data"]["csrf_token"]
    session_cookie = client.cookies.get("redline_session") or ""
    assert any(
        record.levelno == logging.INFO and f"user_id={user_id}" in record.getMessage() and "login" in record.getMessage().lower()
        for record in caplog.records
    )
    for secret in (raw_email, normalized_email, initial_password, csrf_token, session_cookie):
        if secret:
            assert secret not in caplog.text

    # 2. Password change
    caplog.clear()
    with caplog.at_level(logging.INFO, logger="app"):
        change_response = client.post(
            "/api/v1/auth/me/password",
            headers={"X-CSRF-Token": csrf_token},
            json={"current_password": initial_password, "new_password": changed_password},
        )
    assert change_response.status_code == 200
    csrf_token = change_response.json()["data"]["csrf_token"]
    assert any(
        record.levelno == logging.INFO and f"user_id={user_id}" in record.getMessage() and "password_changed" in record.getMessage()
        for record in caplog.records
    )
    for secret in (raw_email, normalized_email, initial_password, changed_password, csrf_token):
        assert secret not in caplog.text

    # 3. Logout
    caplog.clear()
    with caplog.at_level(logging.INFO, logger="app"):
        logout_response = client.post(
            "/api/v1/auth/logout",
            headers={"X-CSRF-Token": csrf_token},
        )
    assert logout_response.status_code == 204
    assert any(
        record.levelno == logging.INFO and f"user_id={user_id}" in record.getMessage() and "logout" in record.getMessage().lower()
        for record in caplog.records
    )
    assert raw_email not in caplog.text
    assert normalized_email not in caplog.text

    # 4. Google login linking an unverified password account (removes password + links Google + logs in)
    monkeypatch.setattr(
        auth_service,
        "verify_google_credential",
        lambda credential: {
            "sub": "google-sub-audit-lifecycle",
            "email": raw_email,
            "email_verified": True,
            "name": "Lifecycle User",
        },
        raising=False,
    )
    caplog.clear()
    with caplog.at_level(logging.INFO, logger="app"):
        google_response = client.post(
            "/api/v1/auth/google",
            json={"credential": google_credential},
        )
    assert google_response.status_code == 200
    assert google_response.json()["data"]["password_removed"] is True
    google_csrf = google_response.json()["data"]["csrf_token"]
    info_messages = [record.getMessage() for record in caplog.records if record.levelno == logging.INFO]
    assert any(f"user_id={user_id}" in msg and "password_removed" in msg for msg in info_messages)
    assert any(f"user_id={user_id}" in msg and "google_linked" in msg for msg in info_messages)
    assert any(f"user_id={user_id}" in msg and "login_success" in msg for msg in info_messages)
    for secret in (raw_email, normalized_email, google_credential, google_csrf):
        assert secret not in caplog.text

    # 5. Setting password on Google-linked passwordless account
    caplog.clear()
    with caplog.at_level(logging.INFO, logger="app"):
        set_response = client.post(
            "/api/v1/auth/me/password/set",
            headers={"X-CSRF-Token": google_csrf},
            json={"new_password": set_password_value},
        )
    assert set_response.status_code == 200
    assert any(
        record.levelno == logging.INFO and f"user_id={user_id}" in record.getMessage() and "password_set" in record.getMessage()
        for record in caplog.records
    )
    for secret in (raw_email, normalized_email, set_password_value, google_csrf):
        assert secret not in caplog.text


def test_failed_google_login_logs_warning_without_raw_email_or_credential(client, monkeypatch, caplog):
    import hashlib
    import logging

    from app.services import auth as auth_service

    raw_email = "Unverified.Google@Example.com"
    normalized_email = "unverified.google@example.com"
    expected_hash = hashlib.sha256(normalized_email.encode("utf-8")).hexdigest()[:12]
    google_credential = "sensitive-unverified-google-token-abc"

    monkeypatch.setattr(
        auth_service,
        "verify_google_credential",
        lambda credential: {
            "sub": "google-sub-unverified-log",
            "email": raw_email,
            "email_verified": False,
            "name": "Unverified Google User",
        },
        raising=False,
    )

    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="app"):
        response = client.post(
            "/api/v1/auth/google",
            json={"credential": google_credential},
        )

    assert response.status_code == 401
    warning_messages = [
        record.getMessage()
        for record in caplog.records
        if record.levelno == logging.WARNING
    ]
    assert any(expected_hash in message and "unverified_email" in message for message in warning_messages)
    assert raw_email not in caplog.text
    assert normalized_email not in caplog.text
    assert google_credential not in caplog.text


def test_auth_entry_endpoints_reject_non_json_content_type(client, monkeypatch):
    import json
    from app.services import auth as auth_service

    monkeypatch.setattr(
        auth_service,
        "verify_google_credential",
        lambda credential: {
            "sub": "google-sub-csrf-ct",
            "email": "csrf-ct@example.com",
            "email_verified": True,
            "name": "CSRF CT User",
        },
        raising=False,
    )

    # Register a user normally so login would otherwise succeed if text/plain were accepted.
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": "csrf-ct@example.com", "display_name": "CSRF CT", "password": "Password123"},
    )
    assert reg.status_code == 201
    client.cookies.clear()

    cases = [
        ("/api/v1/auth/login", {"email": "csrf-ct@example.com", "password": "Password123"}),
        ("/api/v1/auth/register", {"email": "csrf-ct-new@example.com", "display_name": "New", "password": "Password123"}),
        ("/api/v1/auth/google", {"credential": "token-123"}),
    ]
    for path, body in cases:
        response = client.post(
            path,
            content=json.dumps(body),
            headers={"Content-Type": "text/plain"},
        )
        assert response.status_code == 415, f"{path} returned {response.status_code}"
        assert response.json()["detail"] == "Content-Type must be application/json"


def test_auth_entry_endpoints_enforce_origin_and_allow_json_charset(client, monkeypatch):
    import json
    from app.core.config import settings
    from app.services import auth as auth_service

    monkeypatch.setattr(
        auth_service,
        "verify_google_credential",
        lambda credential: {
            "sub": "google-sub-csrf-origin",
            "email": "csrf-google@example.com",
            "email_verified": True,
            "name": "CSRF Origin User",
        },
        raising=False,
    )

    # 1. Valid Origin + application/json; charset=utf-8 succeeds for register
    register_res = client.post(
        "/api/v1/auth/register",
        content=json.dumps({"email": "csrf-origin@example.com", "display_name": "Origin User", "password": "Password123"}),
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "Origin": "http://localhost:5173",
        },
    )
    assert register_res.status_code == 201
    client.cookies.clear()

    # 2. Disallowed Origin rejected with 403 across login, register, google
    for bad_origin in ("https://evil.example.com", "null"):
        for path, body in (
            ("/api/v1/auth/login", {"email": "csrf-origin@example.com", "password": "Password123"}),
            ("/api/v1/auth/register", {"email": "other@example.com", "display_name": "Other", "password": "Password123"}),
            ("/api/v1/auth/google", {"credential": "token-origin"}),
        ):
            res = client.post(
                path,
                json=body,
                headers={"Origin": bad_origin},
            )
            assert res.status_code == 403, f"{path} with Origin={bad_origin} returned {res.status_code}"
            assert res.json()["detail"] == "Origin not allowed"

    # 3. Allowed Origin succeeds for login and google
    login_ok = client.post(
        "/api/v1/auth/login",
        content=json.dumps({"email": "csrf-origin@example.com", "password": "Password123"}),
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "Origin": "http://localhost:5173",
        },
    )
    assert login_ok.status_code == 200
    client.cookies.clear()

    google_ok = client.post(
        "/api/v1/auth/google",
        json={"credential": "token-origin"},
        headers={"Origin": "http://127.0.0.1:5173"},
    )
    assert google_ok.status_code == 200
    client.cookies.clear()

    # 4. Missing Origin (non-browser client) succeeds
    no_origin_res = client.post(
        "/api/v1/auth/login",
        json={"email": "csrf-origin@example.com", "password": "Password123"},
    )
    assert no_origin_res.status_code == 200
    client.cookies.clear()

    # 5. Production-like strict origin list (no regex) rejects unlisted origin
    monkeypatch.setattr(settings, "cors_origins", ("https://www.redlineai.me",), raising=False)
    monkeypatch.setattr(settings, "cors_origin_regex", None, raising=False)
    strict_blocked = client.post(
        "/api/v1/auth/login",
        json={"email": "csrf-origin@example.com", "password": "Password123"},
        headers={"Origin": "http://localhost:5173"},
    )
    assert strict_blocked.status_code == 403
    assert strict_blocked.json()["detail"] == "Origin not allowed"
    strict_ok = client.post(
        "/api/v1/auth/login",
        json={"email": "csrf-origin@example.com", "password": "Password123"},
        headers={"Origin": "https://www.redlineai.me"},
    )
    assert strict_ok.status_code == 200


def test_authenticate_user_runs_verify_password_for_unknown_email_and_passwordless_user(
    client,
    session_factory,
    monkeypatch,
):
    from app.models import User
    from app.services import auth as auth_service

    verify_calls: list[tuple[str, str]] = []
    real_verify = auth_service.verify_password

    def spy_verify(password: str, password_hash: str) -> bool:
        verify_calls.append((password, password_hash))
        return real_verify(password, password_hash)

    monkeypatch.setattr(auth_service, "verify_password", spy_verify)

    unknown_res = client.post(
        "/api/v1/auth/login",
        json={"email": "never-registered@example.com", "password": "SomePassword123"},
    )
    assert unknown_res.status_code == 401
    assert unknown_res.json()["detail"] == "Invalid email or password"
    assert len(verify_calls) == 1
    assert verify_calls[0][0] == "SomePassword123"
    assert verify_calls[0][1].startswith("pbkdf2_sha256$")

    with session_factory() as session:
        session.add(
            User(
                email="google-only-timing@example.com",
                display_name="Google Only",
                password_hash=None,
                google_sub="google-sub-timing-only",
                email_verified=True,
                is_active=True,
            )
        )
        session.commit()

    verify_calls.clear()
    passwordless_res = client.post(
        "/api/v1/auth/login",
        json={"email": "google-only-timing@example.com", "password": "SomePassword123"},
    )
    assert passwordless_res.status_code == 401
    assert passwordless_res.json()["detail"] == "Invalid email or password"
    assert len(verify_calls) == 1
    assert verify_calls[0][1].startswith("pbkdf2_sha256$")
