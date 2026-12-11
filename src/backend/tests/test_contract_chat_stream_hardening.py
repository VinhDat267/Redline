from datetime import timedelta
from io import BytesIO
import time
from types import SimpleNamespace

from docx import Document as DocxDocument
from fastapi import HTTPException
import pytest

from app.models import ChatAttempt
from app.models.mixins import utcnow
from app.services import contract_chat, contract_chat_attempts, contract_chat_stream


def _build_contract_docx(paragraphs: list[tuple[str, str | None]]) -> bytes:
    document = DocxDocument()
    for text, style in paragraphs:
        paragraph = document.add_paragraph(text)
        if style is not None:
            paragraph.style = style

    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _create_contract_chat_session(client, auth_headers) -> dict[str, int]:
    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Stream Hardening Project", "description": "Chat stream hardening"},
        headers=auth_headers,
    )
    assert project_response.status_code == 201
    project_id = project_response.json()["data"]["id"]

    contract_response = client.post(
        f"/api/v1/projects/{project_id}/contracts",
        json={
            "title": "Hardened NDA",
            "contract_type": "NDA",
            "description": "NDA for SSE stream hardening tests",
        },
        headers=auth_headers,
    )
    assert contract_response.status_code == 201
    contract_id = contract_response.json()["data"]["id"]

    draft_response = client.post(
        f"/api/v1/contracts/{contract_id}/drafts",
        files={
            "file": (
                "hardened-nda.docx",
                _build_contract_docx(
                    [
                        ("Limitation of Liability", "Heading 1"),
                        ("The liability cap is limited to $1,000,000.", None),
                        ("Termination", "Heading 1"),
                        ("Either party may terminate for material breach with 30 days notice.", None),
                    ]
                ),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        data={"draft_label": "v1"},
        headers=auth_headers,
    )
    assert draft_response.status_code == 201
    draft_id = draft_response.json()["data"]["id"]
    assert client.post(f"/api/v1/contract-drafts/{draft_id}/parse", headers=auth_headers).status_code == 200

    session_response = client.post(
        f"/api/v1/contracts/{contract_id}/chat/sessions",
        json={"draft_id": draft_id, "title": "Hardening review"},
        headers=auth_headers,
    )
    assert session_response.status_code == 201
    session_id = session_response.json()["data"]["id"]

    return {
        "contract_id": contract_id,
        "draft_id": draft_id,
        "session_id": session_id,
    }


def _create_attempt(client, auth_headers, setup: dict[str, int], *, client_request_id: str, query: str = "What is the liability cap?") -> int:
    response = client.post(
        f"/api/v1/contracts/{setup['contract_id']}/chat/sessions/{setup['session_id']}/attempts",
        json={
            "query": query,
            "draft_id": setup["draft_id"],
            "client_request_id": client_request_id,
        },
        headers=auth_headers,
    )
    assert response.status_code == 201
    return response.json()["data"]["attempt"]["id"]


def test_stream_attempt_rejects_concurrent_replay_with_409(client, auth_headers, session_factory):
    setup = _create_contract_chat_session(client, auth_headers)
    attempt_id = _create_attempt(client, auth_headers, setup, client_request_id="req-replay-001")

    with session_factory() as db:
        claimed = contract_chat_attempts.claim_attempt_for_streaming(db, attempt_id=attempt_id)
        assert claimed.status == "grounding"

    with session_factory() as db:
        with pytest.raises(HTTPException) as exc_info:
            contract_chat_attempts.claim_attempt_for_streaming(db, attempt_id=attempt_id)
        assert exc_info.value.status_code == 409

    replay_response = client.post(
        f"/api/v1/contracts/{setup['contract_id']}/chat/sessions/{setup['session_id']}/attempts/{attempt_id}/stream",
        headers=auth_headers,
    )
    assert replay_response.status_code == 409


def test_stream_attempt_generator_exit_cleans_up_zombie_attempt(client, auth_headers, session_factory):
    setup = _create_contract_chat_session(client, auth_headers)
    attempt_id = _create_attempt(client, auth_headers, setup, client_request_id="req-zombie-001")

    stream = contract_chat_stream.stream_attempt(
        session_factory,
        contract_id=setup["contract_id"],
        chat_session_id=setup["session_id"],
        attempt_id=attempt_id,
    )
    first_frame = next(stream)
    assert first_frame.startswith("event: metadata")
    stream.close()

    with session_factory() as db:
        attempt = db.get(ChatAttempt, attempt_id)
        assert attempt is not None
        assert attempt.status == "cancelled"

    next_attempt_response = client.post(
        f"/api/v1/contracts/{setup['contract_id']}/chat/sessions/{setup['session_id']}/attempts",
        json={
            "query": "Can either party terminate?",
            "draft_id": setup["draft_id"],
            "client_request_id": "req-zombie-002",
        },
        headers=auth_headers,
    )
    assert next_attempt_response.status_code == 201


def test_stale_starting_attempt_expires_automatically_on_new_attempt(client, auth_headers, session_factory):
    setup = _create_contract_chat_session(client, auth_headers)
    stale_attempt_id = _create_attempt(client, auth_headers, setup, client_request_id="req-stale-001")

    # Fresh attempt (< TTL) must still block a concurrent attempt with 409.
    fresh_blocked = client.post(
        f"/api/v1/contracts/{setup['contract_id']}/chat/sessions/{setup['session_id']}/attempts",
        json={
            "query": "What is the termination notice?",
            "draft_id": setup["draft_id"],
            "client_request_id": "req-stale-blocked",
        },
        headers=auth_headers,
    )
    assert fresh_blocked.status_code == 409

    with session_factory() as db:
        stale_attempt = db.get(ChatAttempt, stale_attempt_id)
        assert stale_attempt is not None
        stale_attempt.updated_at = utcnow() - timedelta(seconds=181)
        db.commit()

    new_attempt_response = client.post(
        f"/api/v1/contracts/{setup['contract_id']}/chat/sessions/{setup['session_id']}/attempts",
        json={
            "query": "What is the termination notice?",
            "draft_id": setup["draft_id"],
            "client_request_id": "req-stale-002",
        },
        headers=auth_headers,
    )
    assert new_attempt_response.status_code == 201

    with session_factory() as db:
        expired = db.get(ChatAttempt, stale_attempt_id)
        assert expired is not None
        assert expired.status == "error"


def test_expire_stale_active_attempts_handles_naive_and_aware_timestamps(client, auth_headers, session_factory):
    setup = _create_contract_chat_session(client, auth_headers)
    attempt_id = _create_attempt(client, auth_headers, setup, client_request_id="req-tz-001")

    with session_factory() as db:
        attempt = db.get(ChatAttempt, attempt_id)
        assert attempt is not None
        # Assign naive UTC timestamp in the past (SQLite/Postgres DateTime stores naive)
        attempt.updated_at = utcnow().replace(tzinfo=None) - timedelta(seconds=240)
        db.commit()

    with session_factory() as db:
        expired_count = contract_chat_attempts.expire_stale_active_attempts(
            db,
            chat_session_id=setup["session_id"],
            ttl_seconds=180,
        )
        assert expired_count == 1
        attempt = db.get(ChatAttempt, attempt_id)
        assert attempt is not None
        assert attempt.status == "error"

    # Also test when an aware UTC timestamp is set in the same session before calling expire
    attempt_id_2 = _create_attempt(client, auth_headers, setup, client_request_id="req-tz-002")
    with session_factory() as db:
        attempt2 = db.get(ChatAttempt, attempt_id_2)
        assert attempt2 is not None
        attempt2.status = "grounding"
        attempt2.updated_at = utcnow() - timedelta(seconds=240)
        expired_count_2 = contract_chat_attempts.expire_stale_active_attempts(
            db,
            chat_session_id=setup["session_id"],
            ttl_seconds=180,
        )
        assert expired_count_2 == 1
        refreshed = db.get(ChatAttempt, attempt_id_2)
        assert refreshed is not None
        assert refreshed.status == "error"


def test_stream_attempt_releases_db_session_before_slow_llm_call_and_throttles_cancel_checks(
    app,
    client,
    auth_headers,
    session_factory,
    monkeypatch,
):
    from sqlalchemy import event

    setup = _create_contract_chat_session(client, auth_headers)
    attempt_id = _create_attempt(client, auth_headers, setup, client_request_id="req-pool-001")

    engine = session_factory.kw["bind"]
    pool_state = {"checked_out": 0}

    def on_checkout(*_args):
        pool_state["checked_out"] += 1

    def on_checkin(*_args):
        pool_state["checked_out"] -= 1

    event.listen(engine, "checkout", on_checkout)
    event.listen(engine, "checkin", on_checkin)

    try:
        active_sessions = {"count": 0, "total_opened": 0}
        observed_during_llm: dict[str, int] = {}

        def tracked_session_factory():
            session = session_factory()
            active_sessions["count"] += 1
            active_sessions["total_opened"] += 1
            orig_close = session.close

            def tracked_close():
                try:
                    orig_close()
                finally:
                    active_sessions["count"] -= 1

            session.close = tracked_close
            return session

        app.state.session_factory = tracked_session_factory

        long_content = "The liability cap is strictly limited to $1,000,000. " * 20

        class SlowFakeChatAdapter:
            def generate_contract_chat_answer(self, payload, *, should_cancel=None):
                observed_during_llm["open_sessions_on_entry"] = active_sessions["count"]
                observed_during_llm["checked_out_on_entry"] = pool_state["checked_out"]
                before_polls = active_sessions["total_opened"]
                # Simulate rapid retry/cancel polling inside LLMAdapter._sleep_with_cancel
                for _ in range(10):
                    if should_cancel is not None:
                        assert should_cancel() is False
                    time.sleep(0.01)
                observed_during_llm["open_sessions_after_polls"] = active_sessions["count"]
                observed_during_llm["checked_out_after_polls"] = pool_state["checked_out"]
                observed_during_llm["poll_calls"] = active_sessions["total_opened"] - before_polls
                return SimpleNamespace(
                    content=long_content,
                    provider_used="gemini",
                    fallback_used=False,
                    error_message=None,
                )

        monkeypatch.setattr(contract_chat.settings, "contract_chat_llm_enabled", True)
        monkeypatch.setattr(contract_chat, "get_llm_adapter", lambda: SlowFakeChatAdapter())

        with client.stream(
            "POST",
            f"/api/v1/contracts/{setup['contract_id']}/chat/sessions/{setup['session_id']}/attempts/{attempt_id}/stream",
            headers=auth_headers,
        ) as response:
            assert response.status_code == 200
            body = "".join(response.iter_text())

        assert "event: done" in body
        assert active_sessions["total_opened"] >= 1
        assert observed_during_llm["open_sessions_on_entry"] == 0
        assert observed_during_llm["checked_out_on_entry"] == 0
        assert observed_during_llm["open_sessions_after_polls"] == 0
        assert observed_during_llm["checked_out_after_polls"] == 0
        assert active_sessions["count"] == 0
        assert pool_state["checked_out"] == 0
        # 10 rapid should_cancel() checks in ~0.1s must be throttled by >= 0.5s monotonic window
        assert observed_during_llm["poll_calls"] <= 1
        # Streaming ~38 chunks (1000+ chars) + 10 polls must not open a session per chunk (~38+ calls)
        assert active_sessions["total_opened"] <= 8
    finally:
        event.remove(engine, "checkout", on_checkout)
        event.remove(engine, "checkin", on_checkin)


def test_stream_attempt_generator_exit_after_done_preserves_terminal_status(
    client,
    auth_headers,
    session_factory,
):
    setup = _create_contract_chat_session(client, auth_headers)
    attempt_id = _create_attempt(client, auth_headers, setup, client_request_id="req-terminal-001")

    stream = contract_chat_stream.stream_attempt(
        session_factory,
        contract_id=setup["contract_id"],
        chat_session_id=setup["session_id"],
        attempt_id=attempt_id,
    )
    events = []
    try:
        for frame in stream:
            events.append(frame)
            if frame.startswith("event: done"):
                break
    finally:
        stream.close()

    assert any(frame.startswith("event: done") for frame in events)
    with session_factory() as db:
        attempt = db.get(ChatAttempt, attempt_id)
        assert attempt is not None
        assert attempt.status == "done"
