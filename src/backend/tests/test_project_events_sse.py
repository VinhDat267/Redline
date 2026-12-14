import json
import time

import anyio
import pytest
from fastapi.testclient import TestClient

from app.api.routes import project_events as project_events_route
from app.core.security import AUTH_SESSION_COOKIE_NAME, create_access_token
from app.models import User
from app.services import project_events as project_events_service
from app.services.project_events import ProjectEvent, ProjectEventBroker, get_event_broker


@pytest.fixture(autouse=True)
def reset_event_broker():
    project_events_service._broker = None
    yield
    project_events_service._broker = None


def _register_cookie_client(app, *, email: str, display_name: str, password: str = "redline123"):
    client = TestClient(app)
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "display_name": display_name,
            "password": password,
        },
    )
    assert response.status_code == 201
    payload = response.json()["data"]
    cookie_token = client.cookies.get(AUTH_SESSION_COOKIE_NAME)
    assert cookie_token
    return client, payload["user"], payload["csrf_token"], cookie_token


def _read_next_sse_frame(text_iter) -> str:
    """Read chunks from iter_text() until at least one complete SSE frame arrives."""
    buffer = ""
    for chunk in text_iter:
        buffer += chunk
        if "\n\n" in buffer:
            return buffer
    return buffer


def _read_next_event_frame(text_iter, max_comment_frames: int = 200) -> str:
    """Return the next SSE frame that is not a comment-only keepalive.

    The tests shrink the heartbeat to 0.05s, so on a busy machine extra keepalive
    frames can arrive before the event the test is waiting for.
    """
    buffer = ""
    skipped = 0
    for chunk in text_iter:
        buffer += chunk
        while "\n\n" in buffer:
            frame, buffer = buffer.split("\n\n", 1)
            lines = [line for line in frame.splitlines() if line.strip()]
            if lines and all(line.startswith(":") for line in lines):
                skipped += 1
                assert skipped <= max_comment_frames, "no event frame arrived after many keepalives"
                continue
            return frame + "\n\n"
    return buffer


def test_broker_delivers_event_published_from_sync_worker_thread():
    broker = ProjectEventBroker()

    async def scenario():
        sub = broker.subscribe(101, user_id=1)
        received: list[ProjectEvent | None] = []
        subscribed = anyio.Event()

        async def reader():
            try:
                subscribed.set()
                with anyio.fail_after(2.0):
                    received.append(await anext(sub))
            finally:
                await sub.aclose()

        async with anyio.create_task_group() as tg:
            tg.start_soon(reader)
            await subscribed.wait()
            await anyio.sleep(0.02)
            await anyio.to_thread.run_sync(
                broker.publish,
                ProjectEvent(
                    event_type="document_created",
                    project_id=101,
                    data={"document_id": 7},
                    actor_user_id=2,
                    actor_display_name="Bob",
                ),
            )

        assert len(received) == 1
        assert received[0] is not None
        assert received[0].event_type == "document_created"
        assert received[0].data == {"document_id": 7}

    anyio.run(scenario)


def test_broker_survives_keepalive_timeout_and_delivers_subsequent_event():
    broker = ProjectEventBroker()

    async def scenario():
        sub = broker.subscribe(202, user_id=1, heartbeat_seconds=0.05)
        try:
            with anyio.fail_after(2.0):
                first_tick = await anext(sub)
                assert first_tick is None

                second_tick = await anext(sub)
                assert second_tick is None

                await anyio.to_thread.run_sync(
                    broker.publish,
                    ProjectEvent(
                        event_type="project_updated",
                        project_id=202,
                        data={"name": "After Keepalive"},
                        actor_user_id=9,
                    ),
                )
                delivered = await anext(sub)
                assert delivered is not None
                assert delivered.event_type == "project_updated"
                assert delivered.data == {"name": "After Keepalive"}
        finally:
            await sub.aclose()

    anyio.run(scenario)


def test_sse_endpoint_rejects_query_param_token_without_cookie(app):
    owner_client, owner_user, csrf_token, cookie_token = _register_cookie_client(
        app,
        email="sse-owner@example.com",
        display_name="SSE Owner",
    )
    create_resp = owner_client.post(
        "/api/v1/projects",
        json={"name": "SSE Auth Test", "description": "Cookie only"},
        headers={"X-CSRF-Token": csrf_token},
    )
    assert create_resp.status_code == 201
    project_id = create_resp.json()["data"]["id"]

    anon_client = TestClient(app)
    with anon_client.stream("GET", f"/api/v1/projects/{project_id}/events?token={cookie_token}") as query_resp:
        assert query_resp.status_code == 401

    bearer_token = create_access_token(owner_user["id"], token_version=0)
    with anon_client.stream(
        "GET",
        f"/api/v1/projects/{project_id}/events",
        headers={"Authorization": f"Bearer {bearer_token}"},
    ) as bearer_resp:
        assert bearer_resp.status_code == 401

    with anon_client.stream("GET", f"/api/v1/projects/{project_id}/events") as missing_resp:
        assert missing_resp.status_code == 401

    outsider_client, _, _, _ = _register_cookie_client(
        app,
        email="sse-outsider@example.com",
        display_name="SSE Outsider",
    )
    with outsider_client.stream("GET", f"/api/v1/projects/{project_id}/events") as outsider_resp:
        assert outsider_resp.status_code == 404
    assert get_event_broker().subscriber_count == {}


def test_broker_disconnect_user_terminates_active_subscription():
    broker = ProjectEventBroker()

    async def scenario():
        sub_target = broker.subscribe(10, user_id=1)
        sub_other_user = broker.subscribe(10, user_id=2)
        sub_other_project = broker.subscribe(20, user_id=1)
        started = anyio.Event()
        target_finished = False

        async def consume_target():
            nonlocal target_finished
            try:
                started.set()
                async for _ in sub_target:
                    pass
                target_finished = True
            finally:
                await sub_target.aclose()

        try:
            async with anyio.create_task_group() as tg:
                tg.start_soon(consume_target)
                await started.wait()
                await anyio.sleep(0.02)
                broker.disconnect_user(1, project_id=10)

            assert target_finished is True
            assert broker.subscriber_count == {10: 1, 20: 1}

            broker.publish(ProjectEvent(event_type="ping", project_id=10, actor_user_id=99))
            broker.publish(ProjectEvent(event_type="ping2", project_id=20, actor_user_id=99))
            with anyio.fail_after(1.0):
                ev_other_user = await anext(sub_other_user)
                ev_other_project = await anext(sub_other_project)
            assert ev_other_user is not None and ev_other_user.event_type == "ping"
            assert ev_other_project is not None and ev_other_project.event_type == "ping2"
        finally:
            await sub_other_user.aclose()
            await sub_other_project.aclose()

    anyio.run(scenario)


def test_broker_disconnect_project_and_per_user_cap():
    broker = ProjectEventBroker()

    async def scenario():
        sub_p1_a = broker.subscribe(1, user_id=10)
        sub_p1_b = broker.subscribe(1, user_id=11)
        sub_p2_a = broker.subscribe(2, user_id=10)

        p1_a_done = False
        p1_b_done = False
        ready = 0

        async def wait_p1_a():
            nonlocal p1_a_done, ready
            try:
                ready += 1
                async for _ in sub_p1_a:
                    pass
                p1_a_done = True
            finally:
                await sub_p1_a.aclose()

        async def wait_p1_b():
            nonlocal p1_b_done, ready
            try:
                ready += 1
                async for _ in sub_p1_b:
                    pass
                p1_b_done = True
            finally:
                await sub_p1_b.aclose()

        try:
            async with anyio.create_task_group() as tg:
                tg.start_soon(wait_p1_a)
                tg.start_soon(wait_p1_b)
                while ready < 2:
                    await anyio.sleep(0.01)
                await anyio.sleep(0.02)
                broker.disconnect_project(1)

            assert p1_a_done is True
            assert p1_b_done is True
            assert broker.subscriber_count == {2: 1}
        finally:
            await sub_p2_a.aclose()

        max_subs = project_events_service.MAX_SUBSCRIPTIONS_PER_USER
        subs = [broker.subscribe(99, user_id=55, heartbeat_seconds=5.0) for _ in range(max_subs + 2)]
        try:
            # Start each subscription so even deferred implementations register
            started_count = 0
            evicted_done = 0

            async def run_sub(idx: int, s):
                nonlocal started_count, evicted_done
                try:
                    started_count += 1
                    async for item in s:
                        if item is not None:
                            return
                    evicted_done += 1
                finally:
                    await s.aclose()

            async with anyio.create_task_group() as tg:
                for idx, s in enumerate(subs):
                    tg.start_soon(run_sub, idx, s)
                    await anyio.sleep(0.005)
                await anyio.sleep(0.02)
                assert broker.subscriber_count[99] <= max_subs
                assert evicted_done >= 2
                broker.publish(ProjectEvent(event_type="cap_test", project_id=99, actor_user_id=1))
        finally:
            for s in subs:
                await s.aclose()

    anyio.run(scenario)


def test_sse_endpoint_streams_sync_mutation_events_survives_keepalive_and_releases_db_session(
    app,
    monkeypatch,
):
    orig_session_factory = app.state.session_factory
    active_sessions = {"count": 0, "total_opened": 0}

    def tracked_session_factory():
        session = orig_session_factory()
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
    monkeypatch.setattr(project_events_route, "SSE_HEARTBEAT_SECONDS", 0.05)

    owner_client, _, owner_csrf, _ = _register_cookie_client(
        app,
        email="sse-stream-owner@example.com",
        display_name="Stream Owner",
    )
    create_resp = owner_client.post(
        "/api/v1/projects",
        json={"name": "Realtime Project", "description": "Initial"},
        headers={"X-CSRF-Token": owner_csrf},
    )
    assert create_resp.status_code == 201
    project_id = create_resp.json()["data"]["id"]

    active_sessions["total_opened"] = 0

    with owner_client.stream("GET", f"/api/v1/projects/{project_id}/events?echo=true") as stream_resp:
        assert stream_resp.status_code == 200
        assert stream_resp.headers["content-type"].startswith("text/event-stream")
        text_iter = stream_resp.iter_text()

        connected_frame = _read_next_sse_frame(text_iter)
        assert "event: connected" in connected_frame
        assert f'"project_id": {project_id}' in connected_frame

        # Short-lived auth DB session must already be closed before streaming begins.
        assert active_sessions["total_opened"] >= 1
        assert active_sessions["count"] == 0

        keepalive_frame = _read_next_sse_frame(text_iter)
        assert ": keepalive" in keepalive_frame
        assert active_sessions["count"] == 0

        # Mutate via sync route on a separate client while SSE stream remains open.
        writer_client = TestClient(app)
        writer_client.cookies.set(AUTH_SESSION_COOKIE_NAME, owner_client.cookies.get(AUTH_SESSION_COOKIE_NAME))
        patch_resp = writer_client.patch(
            f"/api/v1/projects/{project_id}",
            json={"name": "Realtime Project Updated"},
            headers={"X-CSRF-Token": owner_csrf},
        )
        assert patch_resp.status_code == 200

        update_frame = _read_next_event_frame(text_iter)
        assert "event: project_update" in update_frame
        data_line = next(line for line in update_frame.splitlines() if line.startswith("data: "))
        payload = json.loads(data_line.removeprefix("data: "))
        assert payload["type"] == "project_updated"
        assert payload["data"]["name"] == "Realtime Project Updated"
        assert active_sessions["count"] == 0

    # Verify default echo=False suppresses same-user events while delivering other-user events
    broker = get_event_broker()
    with owner_client.stream("GET", f"/api/v1/projects/{project_id}/events") as no_echo_resp:
        assert no_echo_resp.status_code == 200
        no_echo_iter = no_echo_resp.iter_text()
        connected_frame = _read_next_sse_frame(no_echo_iter)
        assert "event: connected" in connected_frame

        owner_me = owner_client.get("/api/v1/auth/me").json()["data"]
        broker.publish(
            ProjectEvent(
                event_type="document_created",
                project_id=project_id,
                data={"document_id": 1},
                actor_user_id=owner_me["id"],
            )
        )
        broker.publish(
            ProjectEvent(
                event_type="document_created",
                project_id=project_id,
                data={"document_id": 2},
                actor_user_id=owner_me["id"] + 999,
            )
        )
        other_frame = _read_next_sse_frame(no_echo_iter)
        data_line = next(line for line in other_frame.splitlines() if line.startswith("data: "))
        payload = json.loads(data_line.removeprefix("data: "))
        assert payload["data"]["document_id"] == 2


def test_sse_endpoint_disconnects_on_member_removal_and_project_delete(
    app,
    add_project_member_for_test,
):
    assert hasattr(get_event_broker(), "disconnect_user")
    assert hasattr(get_event_broker(), "disconnect_project")

    owner_client, _, owner_csrf, _ = _register_cookie_client(
        app,
        email="owner-disconnect@example.com",
        display_name="Owner Disconnect",
    )
    member_client, member_user, _, _ = _register_cookie_client(
        app,
        email="member-disconnect@example.com",
        display_name="Member Disconnect",
    )

    create_resp = owner_client.post(
        "/api/v1/projects",
        json={"name": "Disconnect Test", "description": "Testing member/project disconnect"},
        headers={"X-CSRF-Token": owner_csrf},
    )
    assert create_resp.status_code == 201
    project_id = create_resp.json()["data"]["id"]
    member_id = add_project_member_for_test(project_id, member_user["id"], role="reviewer")

    # 1. Removing member disconnects their active SSE stream cleanly
    with member_client.stream("GET", f"/api/v1/projects/{project_id}/events") as stream_resp:
        assert stream_resp.status_code == 200
        text_iter = stream_resp.iter_text()
        connected_frame = _read_next_sse_frame(text_iter)
        assert "event: connected" in connected_frame

        del_member_resp = owner_client.delete(
            f"/api/v1/projects/{project_id}/members/{member_id}",
            headers={"X-CSRF-Token": owner_csrf},
        )
        assert del_member_resp.status_code == 204

        remaining = "".join(text_iter)
        assert "member_removed" in remaining

    # 2. Deleting project disconnects remaining active SSE streams cleanly
    with owner_client.stream("GET", f"/api/v1/projects/{project_id}/events?echo=true") as owner_stream:
        assert owner_stream.status_code == 200
        owner_iter = owner_stream.iter_text()
        connected_frame = _read_next_sse_frame(owner_iter)
        assert "event: connected" in connected_frame

        admin_client = TestClient(app)
        admin_client.cookies.set(AUTH_SESSION_COOKIE_NAME, owner_client.cookies.get(AUTH_SESSION_COOKIE_NAME))
        del_proj_resp = admin_client.delete(
            f"/api/v1/projects/{project_id}",
            headers={"X-CSRF-Token": owner_csrf},
        )
        assert del_proj_resp.status_code == 204

        remaining = "".join(owner_iter)
        assert "project_deleted" in remaining


def test_sse_endpoint_disconnects_on_logout_and_password_change(app):
    assert hasattr(get_event_broker(), "disconnect_user")

    # 1. Logout disconnects active SSE stream
    user_client, _, csrf_token, cookie_token = _register_cookie_client(
        app,
        email="logout-sse@example.com",
        display_name="Logout SSE",
    )
    create_resp = user_client.post(
        "/api/v1/projects",
        json={"name": "Logout SSE Project", "description": "SSE logout disconnect"},
        headers={"X-CSRF-Token": csrf_token},
    )
    assert create_resp.status_code == 201
    project_id = create_resp.json()["data"]["id"]

    with user_client.stream("GET", f"/api/v1/projects/{project_id}/events") as stream_resp:
        assert stream_resp.status_code == 200
        text_iter = stream_resp.iter_text()
        connected_frame = _read_next_sse_frame(text_iter)
        assert "event: connected" in connected_frame

        logout_client = TestClient(app)
        logout_client.cookies.set(AUTH_SESSION_COOKIE_NAME, cookie_token)
        logout_resp = logout_client.post(
            "/api/v1/auth/logout",
            headers={"X-CSRF-Token": csrf_token},
        )
        assert logout_resp.status_code == 204

        assert "".join(text_iter) == ""

    # 2. Password change disconnects active SSE stream
    pw_client, _, pw_csrf, pw_cookie = _register_cookie_client(
        app,
        email="pw-sse@example.com",
        display_name="Password SSE",
    )
    create_resp_2 = pw_client.post(
        "/api/v1/projects",
        json={"name": "Password SSE Project", "description": "SSE password disconnect"},
        headers={"X-CSRF-Token": pw_csrf},
    )
    assert create_resp_2.status_code == 201
    project_id_2 = create_resp_2.json()["data"]["id"]

    with pw_client.stream("GET", f"/api/v1/projects/{project_id_2}/events") as stream_resp:
        assert stream_resp.status_code == 200
        text_iter = stream_resp.iter_text()
        connected_frame = _read_next_sse_frame(text_iter)
        assert "event: connected" in connected_frame

        pw_change_client = TestClient(app)
        pw_change_client.cookies.set(AUTH_SESSION_COOKIE_NAME, pw_cookie)
        pw_resp = pw_change_client.post(
            "/api/v1/auth/me/password",
            json={"current_password": "redline123", "new_password": "newredline123"},
            headers={"X-CSRF-Token": pw_csrf},
        )
        assert pw_resp.status_code == 200

        assert "".join(text_iter) == ""


def test_sse_endpoint_disconnects_on_keepalive_when_token_expired_or_revoked(
    app,
    session_factory,
    monkeypatch,
):
    assert hasattr(app.state, "session_factory")
    monkeypatch.setattr(project_events_route, "SSE_HEARTBEAT_SECONDS", 0.05)

    user_client, user_data, csrf_token, _ = _register_cookie_client(
        app,
        email="keepalive-revoke@example.com",
        display_name="Keepalive Revoke",
    )
    create_resp = user_client.post(
        "/api/v1/projects",
        json={"name": "Keepalive Revoke Project", "description": "Token revocation check"},
        headers={"X-CSRF-Token": csrf_token},
    )
    assert create_resp.status_code == 201
    project_id = create_resp.json()["data"]["id"]

    # 1. Direct DB token_version bump closes stream on next keepalive tick
    with user_client.stream("GET", f"/api/v1/projects/{project_id}/events") as stream_resp:
        assert stream_resp.status_code == 200
        text_iter = stream_resp.iter_text()
        connected_frame = _read_next_sse_frame(text_iter)
        assert "event: connected" in connected_frame

        with session_factory() as db:
            user = db.get(User, user_data["id"])
            assert user is not None
            user.token_version += 1
            db.commit()

        assert "".join(text_iter) == ""

    # Re-login with current token_version
    login_resp = user_client.post(
        "/api/v1/auth/login",
        json={"email": "keepalive-revoke@example.com", "password": "redline123"},
    )
    assert login_resp.status_code == 200

    # 2. Token expiration detected on keepalive tick closes stream
    with user_client.stream("GET", f"/api/v1/projects/{project_id}/events") as stream_resp:
        assert stream_resp.status_code == 200
        text_iter = stream_resp.iter_text()
        connected_frame = _read_next_sse_frame(text_iter)
        assert "event: connected" in connected_frame

        future_epoch = time.time() + (60 * 60 * 24 * 7)
        monkeypatch.setattr(project_events_route.time, "time", lambda: future_epoch)

        assert "".join(text_iter) == ""


def test_content_mutation_routes_publish_events_after_final_commit(
    client,
    auth_headers,
    monkeypatch,
):
    from io import BytesIO
    from docx import Document as DocxDocument
    from sqlalchemy.orm import Session

    def _docx(text: str) -> bytes:
        doc = DocxDocument()
        doc.add_paragraph("1. Clause", style="Heading 1")
        doc.add_paragraph(text)
        buf = BytesIO()
        doc.save(buf)
        return buf.getvalue()

    timeline: list[str] = []
    real_commit = Session.commit
    real_publish = ProjectEventBroker.publish

    def _tracked_commit(self):
        result = real_commit(self)
        timeline.append("commit")
        return result

    def _tracked_publish(self, event):
        timeline.append(f"publish:{event.event_type}")
        return real_publish(self, event)

    monkeypatch.setattr(Session, "commit", _tracked_commit)
    monkeypatch.setattr(ProjectEventBroker, "publish", _tracked_publish)

    def _assert_published_after_commit(label: str) -> None:
        publish_indices = [idx for idx, entry in enumerate(timeline) if entry.startswith("publish:")]
        commit_indices = [idx for idx, entry in enumerate(timeline) if entry == "commit"]
        assert publish_indices, f"{label}: expected at least one publish event, got {timeline}"
        assert commit_indices, f"{label}: expected at least one commit, got {timeline}"
        assert min(publish_indices) > max(commit_indices), (
            f"{label}: publish happened before final commit: {timeline}"
        )

    project_id = client.post(
        "/api/v1/projects",
        json={"name": "Publish Order Project"},
        headers=auth_headers,
    ).json()["data"]["id"]

    # Contract create, draft create, contract delete
    timeline.clear()
    contract_resp = client.post(
        f"/api/v1/projects/{project_id}/contracts",
        json={"title": "Order Contract", "contract_type": "MSA"},
        headers=auth_headers,
    )
    assert contract_resp.status_code == 201
    contract_id = contract_resp.json()["data"]["id"]
    _assert_published_after_commit("create_contract")

    timeline.clear()
    draft_resp = client.post(
        f"/api/v1/contracts/{contract_id}/drafts",
        files={"file": ("v1.docx", _docx("Initial"), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        data={"draft_label": "v1.0"},
        headers=auth_headers,
    )
    assert draft_resp.status_code == 201
    _assert_published_after_commit("create_contract_draft")

    timeline.clear()
    del_contract_resp = client.delete(f"/api/v1/contracts/{contract_id}", headers=auth_headers)
    assert del_contract_resp.status_code == 204
    _assert_published_after_commit("delete_contract")

    # Document create, version create, compare run create, change item review & comment
    timeline.clear()
    doc_resp = client.post(
        f"/api/v1/projects/{project_id}/documents",
        json={"title": "Order Document", "document_type": "SRS"},
        headers=auth_headers,
    )
    assert doc_resp.status_code == 201
    document_id = doc_resp.json()["data"]["id"]
    _assert_published_after_commit("create_document")

    timeline.clear()
    v1_resp = client.post(
        f"/api/v1/documents/{document_id}/versions",
        files={"file": ("v1.docx", _docx("Version one text."), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        data={"version_label": "v1.0"},
        headers=auth_headers,
    )
    assert v1_resp.status_code == 201
    v1_id = v1_resp.json()["data"]["id"]
    _assert_published_after_commit("create_document_version")

    v2_id = client.post(
        f"/api/v1/documents/{document_id}/versions",
        files={"file": ("v2.docx", _docx("Version two text."), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        data={"version_label": "v2.0"},
        headers=auth_headers,
    ).json()["data"]["id"]
    assert client.post(f"/api/v1/document-versions/{v1_id}/parse", headers=auth_headers).status_code == 200
    assert client.post(f"/api/v1/document-versions/{v2_id}/parse", headers=auth_headers).status_code == 200

    timeline.clear()
    compare_resp = client.post(
        f"/api/v1/documents/{document_id}/compare-runs",
        json={"source_version_id": v1_id, "target_version_id": v2_id},
        headers=auth_headers,
    )
    assert compare_resp.status_code == 201
    compare_run_id = compare_resp.json()["data"]["id"]
    _assert_published_after_commit("create_compare_run")

    change_items = client.get(
        f"/api/v1/compare-runs/{compare_run_id}/change-items",
        headers=auth_headers,
    ).json()["data"]
    assert change_items
    change_item_id = change_items[0]["id"]

    timeline.clear()
    patch_ci_resp = client.patch(
        f"/api/v1/change-items/{change_item_id}",
        json={"review_status": "in_review"},
        headers=auth_headers,
    )
    assert patch_ci_resp.status_code == 200
    _assert_published_after_commit("update_change_item")

    timeline.clear()
    comment_resp = client.post(
        f"/api/v1/change-items/{change_item_id}/comments",
        json={"content": "Reviewed after commit"},
        headers=auth_headers,
    )
    assert comment_resp.status_code == 201
    _assert_published_after_commit("create_review_comment")

    # Requirement create, update, delete
    timeline.clear()
    req_resp = client.post(
        f"/api/v1/projects/{project_id}/requirements",
        json={"document_id": document_id, "requirement_code": "REQ-ORD-01", "title": "Order req"},
        headers=auth_headers,
    )
    assert req_resp.status_code == 201
    req_id = req_resp.json()["data"]["id"]
    _assert_published_after_commit("create_requirement")

    timeline.clear()
    assert client.patch(
        f"/api/v1/requirements/{req_id}",
        json={"title": "Order req updated"},
        headers=auth_headers,
    ).status_code == 200
    _assert_published_after_commit("update_requirement")

    timeline.clear()
    assert client.delete(f"/api/v1/requirements/{req_id}", headers=auth_headers).status_code == 204
    _assert_published_after_commit("delete_requirement")

    # Test case create, update, delete
    timeline.clear()
    tc_resp = client.post(
        f"/api/v1/projects/{project_id}/test-cases",
        json={"test_case_code": "TC-ORD-01", "title": "Order tc"},
        headers=auth_headers,
    )
    assert tc_resp.status_code == 201
    tc_id = tc_resp.json()["data"]["id"]
    _assert_published_after_commit("create_test_case")

    timeline.clear()
    assert client.patch(
        f"/api/v1/test-cases/{tc_id}",
        json={"title": "Order tc updated"},
        headers=auth_headers,
    ).status_code == 200
    _assert_published_after_commit("update_test_case")

    timeline.clear()
    assert client.delete(f"/api/v1/test-cases/{tc_id}", headers=auth_headers).status_code == 204
    _assert_published_after_commit("delete_test_case")


def test_sse_endpoint_disconnects_on_google_password_removal_and_password_set(app, monkeypatch):
    from app.services import auth as auth_service

    # 1. Google login removing an unverified local password disconnects active SSE streams
    attacker_client, _, attacker_csrf, _ = _register_cookie_client(
        app,
        email="sse-google-victim@example.com",
        display_name="Pre-Registered Attacker",
    )
    create_resp = attacker_client.post(
        "/api/v1/projects",
        json={"name": "Google Disconnect Project", "description": "SSE disconnect on Google password removal"},
        headers={"X-CSRF-Token": attacker_csrf},
    )
    assert create_resp.status_code == 201
    project_id = create_resp.json()["data"]["id"]

    monkeypatch.setattr(
        auth_service,
        "verify_google_credential",
        lambda credential: {
            "sub": "google-sub-sse-victim",
            "email": "sse-google-victim@example.com",
            "email_verified": True,
            "name": "Real Victim",
        },
        raising=False,
    )

    with attacker_client.stream("GET", f"/api/v1/projects/{project_id}/events") as stream_resp:
        assert stream_resp.status_code == 200
        text_iter = stream_resp.iter_text()
        connected_frame = _read_next_sse_frame(text_iter)
        assert "event: connected" in connected_frame

        victim_client = TestClient(app)
        google_resp = victim_client.post("/api/v1/auth/google", json={"credential": "valid-google-token"})
        assert google_resp.status_code == 200
        assert google_resp.json()["data"]["password_removed"] is True

        assert "".join(text_iter) == ""

    # 2. Setting a password on a Google-linked passwordless account disconnects active SSE streams
    victim_csrf = google_resp.json()["data"]["csrf_token"]
    victim_cookie = victim_client.cookies.get(AUTH_SESSION_COOKIE_NAME)
    assert victim_cookie

    with victim_client.stream("GET", f"/api/v1/projects/{project_id}/events") as stream_resp:
        assert stream_resp.status_code == 200
        text_iter = stream_resp.iter_text()
        connected_frame = _read_next_sse_frame(text_iter)
        assert "event: connected" in connected_frame

        pw_set_client = TestClient(app)
        pw_set_client.cookies.set(AUTH_SESSION_COOKIE_NAME, victim_cookie)
        pw_set_resp = pw_set_client.post(
            "/api/v1/auth/me/password/set",
            json={"new_password": "new-google-password-123"},
            headers={"X-CSRF-Token": victim_csrf},
        )
        assert pw_set_resp.status_code == 200

        assert "".join(text_iter) == ""
