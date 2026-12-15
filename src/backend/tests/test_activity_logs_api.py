"""Tests for project activity log recording and access control."""

from io import BytesIO

from docx import Document as DocxDocument


def _build_docx(lines: list[str]) -> bytes:
    document = DocxDocument()
    for line in lines:
        document.add_paragraph(line)
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def test_project_activity_logs_record_core_document_flow(client, auth_headers):
    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Activity Project", "description": "Activity log coverage"},
        headers=auth_headers,
    )
    assert project_response.status_code == 201
    project_id = project_response.json()["data"]["id"]

    document_response = client.post(
        f"/api/v1/projects/{project_id}/documents",
        json={"title": "Activity Spec", "document_type": "SRS"},
        headers=auth_headers,
    )
    assert document_response.status_code == 201
    document_id = document_response.json()["data"]["id"]

    version_ids = []
    for version_label, lines in [
        ("v1.0", ["The system shall support login."]),
        ("v2.0", ["The system shall support login.", "The system shall support MFA."]),
    ]:
        upload_response = client.post(
            f"/api/v1/documents/{document_id}/versions",
            data={"version_label": version_label},
            files={
                "file": (
                    f"{version_label}.docx",
                    _build_docx(lines),
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
            headers=auth_headers,
        )
        assert upload_response.status_code == 201
        version_id = upload_response.json()["data"]["id"]
        version_ids.append(version_id)

        parse_response = client.post(
            f"/api/v1/document-versions/{version_id}/parse",
            headers=auth_headers,
        )
        assert parse_response.status_code == 200

    compare_response = client.post(
        f"/api/v1/documents/{document_id}/compare-runs",
        json={"source_version_id": version_ids[0], "target_version_id": version_ids[1]},
        headers=auth_headers,
    )
    assert compare_response.status_code == 201

    logs_response = client.get(
        f"/api/v1/projects/{project_id}/activity-logs",
        headers=auth_headers,
    )
    assert logs_response.status_code == 200

    logs = logs_response.json()["data"]
    actions = [log["action"] for log in logs]
    descriptions = [log["description"] for log in logs]

    assert actions[:4] == ["compared", "parsed", "uploaded", "parsed"]
    assert "created" in actions
    assert any('Created document "Activity Spec"' == description for description in descriptions)
    assert all(log["project_id"] == project_id for log in logs)


def test_project_activity_logs_record_contract_facade_flow(client, auth_headers):
    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Contract Activity", "description": "Contract facade audit"},
        headers=auth_headers,
    )
    assert project_response.status_code == 201
    project_id = project_response.json()["data"]["id"]

    contract_response = client.post(
        f"/api/v1/projects/{project_id}/contracts",
        json={
            "title": "Vendor MSA",
            "contract_type": "MSA",
            "description": "Activity contract",
        },
        headers=auth_headers,
    )
    assert contract_response.status_code == 201
    contract_id = contract_response.json()["data"]["id"]

    draft_ids = []
    for draft_label, lines in [
        ("supplier-v1", ["Liability", "The liability cap is $100,000."]),
        ("supplier-v2", ["Liability", "The liability cap is $250,000."]),
    ]:
        upload_response = client.post(
            f"/api/v1/contracts/{contract_id}/drafts",
            data={"draft_label": draft_label},
            files={
                "file": (
                    f"{draft_label}.docx",
                    _build_docx(lines),
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
            headers=auth_headers,
        )
        assert upload_response.status_code == 201
        draft_id = upload_response.json()["data"]["id"]
        draft_ids.append(draft_id)

        parse_response = client.post(
            f"/api/v1/contract-drafts/{draft_id}/parse",
            headers=auth_headers,
        )
        assert parse_response.status_code == 200

    compare_response = client.post(
        f"/api/v1/contracts/{contract_id}/compare-runs",
        json={"source_draft_id": draft_ids[0], "target_draft_id": draft_ids[1]},
        headers=auth_headers,
    )
    assert compare_response.status_code == 201

    logs_response = client.get(
        f"/api/v1/projects/{project_id}/activity-logs",
        headers=auth_headers,
    )
    assert logs_response.status_code == 200

    logs = logs_response.json()["data"]
    actions = [log["action"] for log in logs]
    descriptions = [log["description"] for log in logs]

    assert actions[:6] == ["compared", "parsed", "uploaded", "parsed", "uploaded", "created"]
    assert 'Created contract "Vendor MSA"' in descriptions
    assert 'Uploaded draft "supplier-v1" to "Vendor MSA"' in descriptions
    assert 'Parsed draft "supplier-v2"' in descriptions
    assert 'Created compare run for contract "Vendor MSA"' in descriptions
    assert all(log["project_id"] == project_id for log in logs)


def test_project_activity_logs_record_contract_facade_deletes(client, auth_headers):
    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Contract Delete Activity", "description": "Delete audit"},
        headers=auth_headers,
    )
    assert project_response.status_code == 201
    project_id = project_response.json()["data"]["id"]

    contract_response = client.post(
        f"/api/v1/projects/{project_id}/contracts",
        json={"title": "Delete MSA", "contract_type": "MSA"},
        headers=auth_headers,
    )
    assert contract_response.status_code == 201
    contract_id = contract_response.json()["data"]["id"]

    upload_response = client.post(
        f"/api/v1/contracts/{contract_id}/drafts",
        data={"draft_label": "delete-v1"},
        files={
            "file": (
                "delete-v1.docx",
                _build_docx(["Delete test"]),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        headers=auth_headers,
    )
    assert upload_response.status_code == 201
    draft_id = upload_response.json()["data"]["id"]

    delete_draft_response = client.delete(
        f"/api/v1/contract-drafts/{draft_id}",
        headers=auth_headers,
    )
    assert delete_draft_response.status_code == 204

    delete_contract_response = client.delete(
        f"/api/v1/contracts/{contract_id}",
        headers=auth_headers,
    )
    assert delete_contract_response.status_code == 204

    logs_response = client.get(
        f"/api/v1/projects/{project_id}/activity-logs",
        headers=auth_headers,
    )
    assert logs_response.status_code == 200
    descriptions = [log["description"] for log in logs_response.json()["data"]]

    assert 'Deleted draft "delete-v1" from "Delete MSA"' in descriptions
    assert 'Deleted contract "Delete MSA"' in descriptions


def test_project_activity_logs_require_project_membership(client, register_user):
    owner = register_user(email="activity-owner@example.com")
    outsider = register_user(email="activity-outsider@example.com")

    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Private Activity", "description": "Owner only"},
        headers=owner["headers"],
    )
    assert project_response.status_code == 201
    project_id = project_response.json()["data"]["id"]

    response = client.get(
        f"/api/v1/projects/{project_id}/activity-logs",
        headers=outsider["headers"],
    )

    assert response.status_code == 404


def _fetch_logs(client, project_id: int, headers: dict[str, str]) -> list[dict]:
    response = client.get(f"/api/v1/projects/{project_id}/activity-logs", headers=headers)
    assert response.status_code == 200
    return response.json()["data"]


def _new_logs(before: list[dict], after: list[dict]) -> list[dict]:
    before_ids = {entry["id"] for entry in before}
    return [entry for entry in after if entry["id"] not in before_ids]


def _create_user_with_headers(session_factory, *, email: str, display_name: str) -> dict:
    from app.core.security import create_access_token
    from app.models import User

    with session_factory() as session:
        user = User(
            email=email,
            display_name=display_name,
            password_hash="test-hash",
            email_verified=False,
            is_active=True,
        )
        session.add(user)
        session.commit()
        session.refresh(user)
        token = create_access_token(user.id, token_version=user.token_version)
        return {
            "headers": {"Authorization": f"Bearer {token}"},
            "user": {"id": user.id, "email": user.email, "display_name": user.display_name},
        }


def test_activity_logs_record_membership_and_invitation_lifecycle(client, session_factory):
    owner = _create_user_with_headers(session_factory, email="audit-owner@example.com", display_name="Owner One")
    alice = _create_user_with_headers(session_factory, email="alice.reviewer@example.com", display_name="Alice Reviewer")
    bob = _create_user_with_headers(session_factory, email="bob.editor@example.com", display_name="Bob Editor")
    carol = _create_user_with_headers(session_factory, email="carol.viewer@example.com", display_name="Carol Viewer")
    dave = _create_user_with_headers(session_factory, email="dave.reviewer@example.com", display_name="Dave Reviewer")

    project_resp = client.post(
        "/api/v1/projects",
        json={"name": "Membership Audit Project", "description": "Audit coverage"},
        headers=owner["headers"],
    )
    assert project_resp.status_code == 201
    project_id = project_resp.json()["data"]["id"]
    owner_id = owner["user"]["id"]

    seen_tokens: list[str] = []

    # 1. POST /projects/{id}/members -> invitation_created
    before = _fetch_logs(client, project_id, owner["headers"])
    invite_alice = client.post(
        f"/api/v1/projects/{project_id}/members",
        json={"user_email": alice["user"]["email"], "role": "reviewer"},
        headers=owner["headers"],
    )
    assert invite_alice.status_code == 201
    invite_alice_data = invite_alice.json()["data"]
    alice_inv_id = invite_alice_data["invitation"]["id"]
    seen_tokens.append(invite_alice_data["invite_token"])

    after = _fetch_logs(client, project_id, owner["headers"])
    delta = _new_logs(before, after)
    assert len(delta) == 1
    assert delta[0]["action"] == "created"
    assert delta[0]["entity_type"] == "invitation"
    assert delta[0]["entity_id"] == alice_inv_id
    assert delta[0]["user_id"] == owner_id
    assert "reviewer" in delta[0]["description"].lower()
    assert "@" not in delta[0]["description"]

    # 2. POST /projects/{id}/invitations/{inv}/link -> link_rotated
    before = after
    rotate_resp = client.post(
        f"/api/v1/projects/{project_id}/invitations/{alice_inv_id}/link",
        headers=owner["headers"],
    )
    assert rotate_resp.status_code == 200
    rotated_token = rotate_resp.json()["data"]["invite_token"]
    seen_tokens.append(rotated_token)

    after = _fetch_logs(client, project_id, owner["headers"])
    delta = _new_logs(before, after)
    assert len(delta) == 1
    assert delta[0]["action"] == "link_rotated"
    assert delta[0]["entity_type"] == "invitation"
    assert delta[0]["entity_id"] == alice_inv_id
    assert delta[0]["user_id"] == owner_id
    assert rotated_token not in delta[0]["description"]
    assert "@" not in delta[0]["description"]

    # 3. POST /auth/project-invitations/{id}/accept -> accepted (actor = accepting user)
    before = after
    accept_resp = client.post(
        f"/api/v1/auth/project-invitations/{alice_inv_id}/accept",
        json={"invite_token": rotated_token},
        headers=alice["headers"],
    )
    assert accept_resp.status_code == 200
    alice_member_id = accept_resp.json()["data"]["member"]["id"]

    after = _fetch_logs(client, project_id, owner["headers"])
    delta = _new_logs(before, after)
    assert len(delta) == 1
    assert delta[0]["action"] == "accepted"
    assert delta[0]["entity_type"] == "invitation"
    assert delta[0]["entity_id"] == alice_inv_id
    assert delta[0]["user_id"] == alice["user"]["id"]
    assert "Alice Reviewer" in delta[0]["description"]
    assert "joined" in delta[0]["description"].lower()
    assert "reviewer" in delta[0]["description"].lower()

    # 4. PATCH /projects/{id}/members/{member_id} -> role_changed (reviewer -> editor)
    before = after
    patch_editor = client.patch(
        f"/api/v1/projects/{project_id}/members/{alice_member_id}",
        json={"role": "editor"},
        headers=owner["headers"],
    )
    assert patch_editor.status_code == 200

    after = _fetch_logs(client, project_id, owner["headers"])
    delta = _new_logs(before, after)
    assert len(delta) == 1
    assert delta[0]["action"] == "role_changed"
    assert delta[0]["entity_type"] == "member"
    assert delta[0]["entity_id"] == alice_member_id
    assert delta[0]["user_id"] == owner_id
    assert "Alice Reviewer" in delta[0]["description"]
    assert "reviewer" in delta[0]["description"]
    assert "editor" in delta[0]["description"]

    # 5. PATCH /projects/{id}/members/{member_id} -> granting owner access (editor -> owner)
    before = after
    patch_owner = client.patch(
        f"/api/v1/projects/{project_id}/members/{alice_member_id}",
        json={"role": "owner"},
        headers=owner["headers"],
    )
    assert patch_owner.status_code == 200

    after = _fetch_logs(client, project_id, owner["headers"])
    delta = _new_logs(before, after)
    assert len(delta) == 1
    assert delta[0]["action"] == "role_changed"
    assert delta[0]["entity_type"] == "member"
    assert delta[0]["entity_id"] == alice_member_id
    assert delta[0]["user_id"] == owner_id
    assert "editor" in delta[0]["description"]
    assert "owner" in delta[0]["description"]

    # 6. No-op role update (owner -> owner) produces no entry
    before = after
    noop_patch = client.patch(
        f"/api/v1/projects/{project_id}/members/{alice_member_id}",
        json={"role": "owner"},
        headers=owner["headers"],
    )
    assert noop_patch.status_code == 200

    after = _fetch_logs(client, project_id, owner["headers"])
    assert _new_logs(before, after) == []

    # 7. DELETE /projects/{id}/members/{member_id} -> removed
    before = after
    delete_member = client.delete(
        f"/api/v1/projects/{project_id}/members/{alice_member_id}",
        headers=owner["headers"],
    )
    assert delete_member.status_code == 204

    after = _fetch_logs(client, project_id, owner["headers"])
    delta = _new_logs(before, after)
    assert len(delta) == 1
    assert delta[0]["action"] == "removed"
    assert delta[0]["entity_type"] == "member"
    assert delta[0]["entity_id"] == alice_member_id
    assert delta[0]["user_id"] == owner_id
    assert "Alice Reviewer" in delta[0]["description"]
    assert "owner" in delta[0]["description"]

    # 8. DELETE /projects/{id}/invitations/{inv} -> revoked
    invite_bob = client.post(
        f"/api/v1/projects/{project_id}/members",
        json={"user_email": bob["user"]["email"], "role": "editor"},
        headers=owner["headers"],
    )
    assert invite_bob.status_code == 201
    bob_inv_id = invite_bob.json()["data"]["invitation"]["id"]
    seen_tokens.append(invite_bob.json()["data"]["invite_token"])

    before = _fetch_logs(client, project_id, owner["headers"])
    revoke_bob = client.delete(
        f"/api/v1/projects/{project_id}/invitations/{bob_inv_id}",
        headers=owner["headers"],
    )
    assert revoke_bob.status_code == 204

    after = _fetch_logs(client, project_id, owner["headers"])
    delta = _new_logs(before, after)
    assert len(delta) == 1
    assert delta[0]["action"] == "revoked"
    assert delta[0]["entity_type"] == "invitation"
    assert delta[0]["entity_id"] == bob_inv_id
    assert delta[0]["user_id"] == owner_id

    # 9. POST /auth/project-invitations/{id}/decline -> declined
    invite_carol = client.post(
        f"/api/v1/projects/{project_id}/members",
        json={"user_email": carol["user"]["email"], "role": "viewer"},
        headers=owner["headers"],
    )
    assert invite_carol.status_code == 201
    carol_inv_id = invite_carol.json()["data"]["invitation"]["id"]
    carol_token = invite_carol.json()["data"]["invite_token"]
    seen_tokens.append(carol_token)

    before = _fetch_logs(client, project_id, owner["headers"])
    decline_carol = client.post(
        f"/api/v1/auth/project-invitations/{carol_inv_id}/decline",
        json={"invite_token": carol_token},
        headers=carol["headers"],
    )
    assert decline_carol.status_code == 200

    after = _fetch_logs(client, project_id, owner["headers"])
    delta = _new_logs(before, after)
    assert len(delta) == 1
    assert delta[0]["action"] == "declined"
    assert delta[0]["entity_type"] == "invitation"
    assert delta[0]["entity_id"] == carol_inv_id
    assert delta[0]["user_id"] == carol["user"]["id"]

    # 10. POST /projects/{id}/invitations/{inv}/decline -> declined
    invite_dave = client.post(
        f"/api/v1/projects/{project_id}/members",
        json={"user_email": dave["user"]["email"], "role": "reviewer"},
        headers=owner["headers"],
    )
    assert invite_dave.status_code == 201
    dave_inv_id = invite_dave.json()["data"]["invitation"]["id"]
    dave_token = invite_dave.json()["data"]["invite_token"]
    seen_tokens.append(dave_token)

    before = _fetch_logs(client, project_id, owner["headers"])
    decline_dave = client.post(
        f"/api/v1/projects/{project_id}/invitations/{dave_inv_id}/decline",
        json={"invite_token": dave_token},
        headers=dave["headers"],
    )
    assert decline_dave.status_code == 204

    after = _fetch_logs(client, project_id, owner["headers"])
    delta = _new_logs(before, after)
    assert len(delta) == 1
    assert delta[0]["action"] == "declined"
    assert delta[0]["entity_type"] == "invitation"
    assert delta[0]["entity_id"] == dave_inv_id
    assert delta[0]["user_id"] == dave["user"]["id"]

    # Privacy guarantee across all recorded entries: no emails and no invite tokens
    for entry in after:
        for field_value in entry.values():
            if isinstance(field_value, str):
                assert "@" not in field_value
                for token in seen_tokens:
                    assert token not in field_value


def test_activity_logs_handle_member_added_branch_and_blank_display_name(
    client,
    register_user,
    session_factory,
    monkeypatch,
):
    from app.models import ProjectMember, User
    from app.services import projects as project_service

    owner = register_user(email="branch-owner@example.com", display_name="Branch Owner")
    nameless = register_user(email="nameless.member@example.com", display_name="Temporary Name")

    with session_factory() as session:
        user_row = session.get(User, nameless["user"]["id"])
        assert user_row is not None
        user_row.display_name = "   "
        session.commit()

    project_resp = client.post(
        "/api/v1/projects",
        json={"name": "Branch Activity Project", "description": "member_added + fallback"},
        headers=owner["headers"],
    )
    assert project_resp.status_code == 201
    project_id = project_resp.json()["data"]["id"]

    def fake_create_member_added(session, pid, payload, actor_user_id):
        member = ProjectMember(project_id=pid, user_id=nameless["user"]["id"], role=payload.role)
        session.add(member)
        session.commit()
        session.refresh(member)
        return {
            "result_type": "member_added",
            "member": member,
            "invitation": None,
            "invite_token": None,
            "message": "Member added directly.",
        }

    monkeypatch.setattr(project_service, "create_project_member", fake_create_member_added)

    before = _fetch_logs(client, project_id, owner["headers"])
    add_resp = client.post(
        f"/api/v1/projects/{project_id}/members",
        json={"user_email": nameless["user"]["email"], "role": "reviewer"},
        headers=owner["headers"],
    )
    assert add_resp.status_code == 201
    member_id = add_resp.json()["data"]["member"]["id"]

    after = _fetch_logs(client, project_id, owner["headers"])
    delta = _new_logs(before, after)
    assert len(delta) == 1
    assert delta[0]["action"] == "added"
    assert delta[0]["entity_type"] == "member"
    assert delta[0]["entity_id"] == member_id
    assert delta[0]["user_id"] == owner["user"]["id"]
    assert "a member" in delta[0]["description"]
    assert "reviewer" in delta[0]["description"]
    assert "@" not in delta[0]["description"]

    # Blank display name also falls back to "a member" on role change and removal
    before = after
    patch_resp = client.patch(
        f"/api/v1/projects/{project_id}/members/{member_id}",
        json={"role": "editor"},
        headers=owner["headers"],
    )
    assert patch_resp.status_code == 200
    after = _fetch_logs(client, project_id, owner["headers"])
    delta = _new_logs(before, after)
    assert len(delta) == 1
    assert "a member" in delta[0]["description"]
    assert "@" not in delta[0]["description"]

    before = after
    del_resp = client.delete(
        f"/api/v1/projects/{project_id}/members/{member_id}",
        headers=owner["headers"],
    )
    assert del_resp.status_code == 204
    after = _fetch_logs(client, project_id, owner["headers"])
    delta = _new_logs(before, after)
    assert len(delta) == 1
    assert "a member" in delta[0]["description"]
    assert "@" not in delta[0]["description"]


def test_activity_logs_do_not_record_forbidden_or_failed_membership_changes(
    client,
    session_factory,
    add_project_member_for_test,
):
    owner = _create_user_with_headers(session_factory, email="guard-owner@example.com", display_name="Guard Owner")
    admin = _create_user_with_headers(session_factory, email="guard-admin@example.com", display_name="Guard Admin")
    reviewer = _create_user_with_headers(session_factory, email="guard-reviewer@example.com", display_name="Guard Reviewer")
    outsider = _create_user_with_headers(session_factory, email="guard-outsider@example.com", display_name="Guard Outsider")

    project_resp = client.post(
        "/api/v1/projects",
        json={"name": "Guard Audit Project", "description": "Forbidden actions"},
        headers=owner["headers"],
    )
    assert project_resp.status_code == 201
    project_id = project_resp.json()["data"]["id"]

    admin_member_id = add_project_member_for_test(project_id, admin["user"]["id"], role="admin")
    reviewer_member_id = add_project_member_for_test(project_id, reviewer["user"]["id"], role="reviewer")

    # Create one pending invitation so we can test unauthorized rotate/revoke/accept/decline
    inv_resp = client.post(
        f"/api/v1/projects/{project_id}/members",
        json={"user_email": "pending.person@example.com", "role": "viewer"},
        headers=owner["headers"],
    )
    assert inv_resp.status_code == 201
    inv_id = inv_resp.json()["data"]["invitation"]["id"]
    inv_token = inv_resp.json()["data"]["invite_token"]

    # Look up owner's own member id
    members_resp = client.get(f"/api/v1/projects/{project_id}/members", headers=owner["headers"])
    owner_member_id = next(
        m["id"] for m in members_resp.json()["data"] if m["user_id"] == owner["user"]["id"]
    )

    baseline_logs = _fetch_logs(client, project_id, owner["headers"])

    # Non-admin attempts
    assert (
        client.patch(
            f"/api/v1/projects/{project_id}/members/{admin_member_id}",
            json={"role": "viewer"},
            headers=reviewer["headers"],
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/projects/{project_id}/members",
            json={"user_email": "new.person@example.com", "role": "viewer"},
            headers=reviewer["headers"],
        ).status_code
        == 403
    )
    assert (
        client.delete(
            f"/api/v1/projects/{project_id}/members/{admin_member_id}",
            headers=reviewer["headers"],
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/projects/{project_id}/invitations/{inv_id}/link",
            headers=reviewer["headers"],
        ).status_code
        == 403
    )
    assert (
        client.delete(
            f"/api/v1/projects/{project_id}/invitations/{inv_id}",
            headers=reviewer["headers"],
        ).status_code
        == 403
    )

    # Admin attempting to grant owner access -> 403
    assert (
        client.patch(
            f"/api/v1/projects/{project_id}/members/{reviewer_member_id}",
            json={"role": "owner"},
            headers=admin["headers"],
        ).status_code
        == 403
    )

    # Owner attempting to remove the last owner -> 409
    assert (
        client.delete(
            f"/api/v1/projects/{project_id}/members/{owner_member_id}",
            headers=owner["headers"],
        ).status_code
        == 409
    )

    # Outsider attempting to accept or decline someone else's invitation -> 404
    assert (
        client.post(
            f"/api/v1/auth/project-invitations/{inv_id}/accept",
            json={"invite_token": inv_token},
            headers=outsider["headers"],
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/projects/{project_id}/invitations/{inv_id}/decline",
            json={"invite_token": inv_token},
            headers=outsider["headers"],
        ).status_code
        == 404
    )

    # Zero new logs recorded; non-admin member reading logs sees no email or invite token
    reviewer_logs = _fetch_logs(client, project_id, reviewer["headers"])
    assert _new_logs(baseline_logs, reviewer_logs) == []
    for entry in reviewer_logs:
        assert "@" not in entry["description"]
        assert inv_token not in entry["description"]

