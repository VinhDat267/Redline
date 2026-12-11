from datetime import datetime, timezone
from io import BytesIO
import time
from types import SimpleNamespace

from docx import Document as DocxDocument
from fastapi import HTTPException
import pytest
from sqlalchemy import select
from sqlalchemy.dialects import postgresql
from starlette.requests import Request

from app.core.config import settings
from app.models.auth_rate_limit_bucket import AuthRateLimitBucket
from app.services import ai_rate_limit
from app.services import auth_rate_limit
from app.services import demo as demo_service


def _build_contract_docx() -> bytes:
    document = DocxDocument()
    document.add_paragraph("Limitation of Liability", style="Heading 1")
    document.add_paragraph("Liability is capped at fees paid in the prior twelve months.")
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _create_contract_chat_session(client, headers: dict[str, str]) -> dict[str, int]:
    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Rate Limit Chat Project", "description": "Rate limit test"},
        headers=headers,
    )
    assert project_response.status_code == 201
    project_id = project_response.json()["data"]["id"]

    contract_response = client.post(
        f"/api/v1/projects/{project_id}/contracts",
        json={
            "title": "Master Agreement",
            "contract_type": "MSA",
            "description": "Test contract",
        },
        headers=headers,
    )
    assert contract_response.status_code == 201
    contract_id = contract_response.json()["data"]["id"]

    draft_response = client.post(
        f"/api/v1/contracts/{contract_id}/drafts",
        files={
            "file": (
                "master-agreement.docx",
                _build_contract_docx(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        data={"draft_label": "v1.0"},
        headers=headers,
    )
    assert draft_response.status_code == 201
    draft_id = draft_response.json()["data"]["id"]

    parse_response = client.post(f"/api/v1/contract-drafts/{draft_id}/parse", headers=headers)
    assert parse_response.status_code == 200

    session_response = client.post(
        f"/api/v1/contracts/{contract_id}/chat/sessions",
        json={"draft_id": draft_id, "title": "Rate limit session"},
        headers=headers,
    )
    assert session_response.status_code == 201
    session_id = session_response.json()["data"]["id"]

    return {
        "contract_id": contract_id,
        "draft_id": draft_id,
        "session_id": session_id,
    }


def _make_request(
    *,
    headers: list[tuple[bytes, bytes]] | None = None,
    client: tuple[str, int] | None = ("127.0.0.1", 50000),
) -> Request:
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/v1/auth/login",
        "headers": headers or [],
        "client": client,
    }
    return Request(scope)


def test_ai_rate_limit_purge_does_not_reset_active_auth_login_lockout(
    client,
    auth_headers,
    session_factory,
    monkeypatch,
):
    monkeypatch.setattr(settings, "auth_rate_limit_window_seconds", 300, raising=False)
    monkeypatch.setattr(settings, "auth_login_rate_limit_max_attempts", 5, raising=False)
    monkeypatch.setattr(settings, "ai_rate_limit_window_seconds", 60, raising=False)

    chat_setup = _create_contract_chat_session(client, auth_headers)

    register_response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "lockout-target@example.com",
            "display_name": "Lockout Target",
            "password": "correct-password-123",
        },
    )
    assert register_response.status_code == 201
    client.cookies.clear()

    clock = {"now": 1200}
    monkeypatch.setattr(time, "time", lambda: float(clock["now"]))

    for _ in range(5):
        failed = client.post(
            "/api/v1/auth/login",
            json={"email": "lockout-target@example.com", "password": "wrong-password-123"},
        )
        assert failed.status_code == 401

    locked = client.post(
        "/api/v1/auth/login",
        json={"email": "lockout-target@example.com", "password": "wrong-password-123"},
    )
    assert locked.status_code == 429

    with session_factory() as session:
        auth_buckets = session.scalars(
            select(AuthRateLimitBucket).where(AuthRateLimitBucket.bucket_key.like("auth:login:%"))
        ).all()
        assert auth_buckets
        assert all(bucket.window_start_epoch == 1200 for bucket in auth_buckets)
        assert all(bucket.expires_at_epoch == 1500 for bucket in auth_buckets)

    # Advance past the 60s AI window, but still inside the 300s auth window [1200, 1500)
    clock["now"] = 1330
    attempt_response = client.post(
        f"/api/v1/contracts/{chat_setup['contract_id']}/chat/sessions/{chat_setup['session_id']}/attempts",
        json={
            "draft_id": chat_setup["draft_id"],
            "query": "What is the liability cap?",
            "client_request_id": "rate-limit-isolation-attempt-1",
        },
        headers=auth_headers,
    )
    assert attempt_response.status_code == 201

    # Active auth lockout must still enforce 429 at t=1331
    clock["now"] = 1331
    still_locked = client.post(
        "/api/v1/auth/login",
        json={"email": "lockout-target@example.com", "password": "wrong-password-123"},
    )
    assert still_locked.status_code == 429

    # Once past expires_at_epoch (t=1500), expired auth buckets are purged/reset
    clock["now"] = 1500
    after_expiry = client.post(
        "/api/v1/auth/login",
        json={"email": "lockout-target@example.com", "password": "wrong-password-123"},
    )
    assert after_expiry.status_code == 401


def test_get_client_ip_respects_trusted_proxy_hops(monkeypatch):
    monkeypatch.setattr(settings, "trusted_proxy_hops", 0, raising=False)
    req_zero_hops = _make_request(
        headers=[(b"x-forwarded-for", b"203.0.113.5, 10.0.0.1")],
        client=("192.0.2.10", 443),
    )
    assert auth_rate_limit.get_client_ip(req_zero_hops) == "192.0.2.10"

    monkeypatch.setattr(settings, "trusted_proxy_hops", 1, raising=False)
    req_one_hop = _make_request(
        headers=[(b"x-forwarded-for", b"198.51.100.99, 203.0.113.5")],
        client=("10.0.0.1", 443),
    )
    assert auth_rate_limit.get_client_ip(req_one_hop) == "203.0.113.5"

    monkeypatch.setattr(settings, "trusted_proxy_hops", 2, raising=False)
    req_two_hops = _make_request(
        headers=[(b"x-forwarded-for", b"198.51.100.99, 203.0.113.5, 10.0.0.2")],
        client=("10.0.0.1", 443),
    )
    assert auth_rate_limit.get_client_ip(req_two_hops) == "203.0.113.5"

    monkeypatch.setattr(settings, "trusted_proxy_hops", 4, raising=False)
    req_fewer_parts = _make_request(
        headers=[(b"x-forwarded-for", b"203.0.113.5, 10.0.0.2")],
        client=("10.0.0.1", 443),
    )
    assert auth_rate_limit.get_client_ip(req_fewer_parts) == "203.0.113.5"

    req_blank_xff = _make_request(
        headers=[(b"x-forwarded-for", b" , , ")],
        client=("192.0.2.20", 443),
    )
    assert auth_rate_limit.get_client_ip(req_blank_xff) == "192.0.2.20"

    req_no_client = _make_request(headers=[], client=None)
    assert auth_rate_limit.get_client_ip(req_no_client) == "unknown"


@pytest.mark.parametrize(
    "forwarded_host",
    [b"invalid-host", b"x" * 600, b"fe80::1%zone"],
    ids=["invalid", "overlong", "scoped-ipv6"],
)
def test_get_client_ip_falls_back_for_invalid_forwarded_address(monkeypatch, forwarded_host):
    monkeypatch.setattr(settings, "trusted_proxy_hops", 1)
    request = _make_request(
        headers=[(b"x-forwarded-for", forwarded_host)],
        client=("192.0.2.10", 443),
    )

    assert auth_rate_limit.get_client_ip(request) == "192.0.2.10"


def test_get_client_ip_normalizes_forwarded_ipv6(monkeypatch):
    monkeypatch.setattr(settings, "trusted_proxy_hops", 1)
    request = _make_request(
        headers=[(b"x-forwarded-for", b"2001:0DB8:0:0:0:0:0:1")],
        client=("192.0.2.10", 443),
    )

    assert auth_rate_limit.get_client_ip(request) == "2001:db8::1"


def test_get_client_ip_uses_unknown_for_invalid_socket_host(monkeypatch):
    monkeypatch.setattr(settings, "trusted_proxy_hops", 0)
    request = _make_request(headers=[], client=("invalid-host", 443))

    assert auth_rate_limit.get_client_ip(request) == "unknown"


def test_chat_endpoints_check_access_before_consuming_ai_rate_limit(
    client,
    auth_headers,
    register_user,
    session_factory,
):
    chat_setup = _create_contract_chat_session(client, auth_headers)
    outsider = register_user(email="chat-outsider@example.com", display_name="Chat Outsider")
    outsider_id = outsider["user"]["id"]

    for _ in range(settings.ai_chat_rate_limit_max_attempts + 2):
        attempt_res = client.post(
            f"/api/v1/contracts/{chat_setup['contract_id']}/chat/sessions/{chat_setup['session_id']}/attempts",
            json={
                "draft_id": chat_setup["draft_id"],
                "query": "Unauthorized probe",
                "client_request_id": "outsider-probe",
            },
            headers=outsider["headers"],
        )
        assert attempt_res.status_code == 404

    message_res = client.post(
        f"/api/v1/contracts/{chat_setup['contract_id']}/chat/sessions/{chat_setup['session_id']}/messages",
        json={"query": "Unauthorized message probe"},
        headers=outsider["headers"],
    )
    assert message_res.status_code == 404

    stream_res = client.post(
        f"/api/v1/contracts/{chat_setup['contract_id']}/chat/sessions/{chat_setup['session_id']}/messages/stream",
        json={"query": "Unauthorized stream probe"},
        headers=outsider["headers"],
    )
    assert stream_res.status_code == 404

    with session_factory() as session:
        outsider_buckets = session.scalars(
            select(AuthRateLimitBucket).where(
                AuthRateLimitBucket.bucket_key.in_(
                    [
                        f"ai:chat-attempt:user:{outsider_id}",
                        f"ai:chat:user:{outsider_id}",
                    ]
                )
            )
        ).all()
        assert outsider_buckets == []


def test_demo_seed_checks_disabled_before_rate_limit_and_enforces_limit(
    client,
    auth_headers,
    session_factory,
    monkeypatch,
):
    monkeypatch.setattr(settings, "demo_seed_enabled", False, raising=False)
    for _ in range(10):
        disabled_res = client.post("/api/v1/demo/seed", headers=auth_headers)
        assert disabled_res.status_code == 403

    with session_factory() as session:
        demo_buckets = session.scalars(
            select(AuthRateLimitBucket).where(AuthRateLimitBucket.bucket_key.like("demo:seed:%"))
        ).all()
        assert demo_buckets == []

    monkeypatch.setattr(settings, "demo_seed_enabled", True, raising=False)
    monkeypatch.setattr(settings, "ai_summary_rate_limit_max_attempts", 2, raising=False)
    monkeypatch.setattr(
        demo_service,
        "seed_demo_workspace",
        lambda database, user: {
            "project": SimpleNamespace(
                id=1,
                name="Demo",
                description="Demo",
                document_count=0,
                created_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc),
            ),
            "documents_seeded": 0,
            "versions_seeded": 0,
        },
    )
    monkeypatch.setattr("app.api.routes.demo.project_service.count_project_documents", lambda database, pid: 0)

    assert client.post("/api/v1/demo/seed", headers=auth_headers).status_code == 200
    assert client.post("/api/v1/demo/seed", headers=auth_headers).status_code == 200

    limited = client.post("/api/v1/demo/seed", headers=auth_headers)
    assert limited.status_code == 429
    assert limited.headers["retry-after"].isdigit()


def test_ai_requirement_extraction_rate_limit_enforces_limit(session_factory, monkeypatch):
    monkeypatch.setattr(settings, "ai_summary_rate_limit_max_attempts", 2, raising=False)
    monkeypatch.setattr(settings, "ai_rate_limit_window_seconds", 60, raising=False)

    with session_factory() as session:
        ai_rate_limit.enforce_ai_requirement_extraction_rate_limit(session, user_id=77)
        ai_rate_limit.enforce_ai_requirement_extraction_rate_limit(session, user_id=77)
        with pytest.raises(HTTPException) as exc_info:
            ai_rate_limit.enforce_ai_requirement_extraction_rate_limit(session, user_id=77)

    assert exc_info.value.status_code == 429
    assert exc_info.value.headers["Retry-After"].isdigit()


def test_postgresql_upsert_statement_compiles_and_multi_key_rollback(session_factory, monkeypatch):
    from app.services.rate_limit_store import (
        build_postgresql_upsert_statement,
        hit_rate_limit_buckets,
    )

    stmt = build_postgresql_upsert_statement(
        "auth:login:ip:198.51.100.1",
        window_start=1200,
        now_epoch=1210,
        expires_at=1500,
    )
    compiled = str(stmt.compile(dialect=postgresql.dialect()))
    assert "INSERT INTO auth_rate_limit_buckets" in compiled
    assert "ON CONFLICT (bucket_key) DO UPDATE SET" in compiled
    assert "CASE WHEN" in compiled
    assert "expires_at_epoch" in compiled
    assert "RETURNING" in compiled

    clock = {"now": 1200}
    monkeypatch.setattr(time, "time", lambda: float(clock["now"]))

    with session_factory() as session:
        assert hit_rate_limit_buckets(session, ["k-limited"], max_attempts=1, window_seconds=60) is None
        retry_after = hit_rate_limit_buckets(
            session,
            ["k-other", "k-limited"],
            max_attempts=1,
            window_seconds=60,
        )
        assert retry_after == 60
        other_bucket = session.scalar(
            select(AuthRateLimitBucket).where(AuthRateLimitBucket.bucket_key == "k-other")
        )
        assert other_bucket is None
