import pytest
from sqlalchemy.exc import IntegrityError

from app.models import CompareRun, Document, DocumentParseRun, DocumentVersion, Project


def test_project_crud_flow(client, auth_headers):
    create_response = client.post(
        "/api/v1/projects",
        json={"name": "Contract Review Demo", "description": "Current demo workspace"},
        headers=auth_headers,
    )

    assert create_response.status_code == 201
    created_project = create_response.json()["data"]
    assert created_project["name"] == "Contract Review Demo"
    assert created_project["document_count"] == 0
    project_id = created_project["id"]

    for title in ("Master Services Agreement", "Statement of Work"):
        document_response = client.post(
            f"/api/v1/projects/{project_id}/documents",
            json={"title": title, "document_type": "contract"},
            headers=auth_headers,
        )
        assert document_response.status_code == 201

    list_response = client.get("/api/v1/projects", headers=auth_headers)
    assert list_response.status_code == 200
    listed_project = next(project for project in list_response.json()["data"] if project["id"] == project_id)
    assert listed_project["document_count"] == 2

    detail_response = client.get(f"/api/v1/projects/{project_id}", headers=auth_headers)
    assert detail_response.status_code == 200
    assert detail_response.json()["data"]["description"] == "Current demo workspace"
    assert detail_response.json()["data"]["document_count"] == 2

    update_response = client.patch(
        f"/api/v1/projects/{project_id}",
        json={"name": "Contract Review Workspace", "description": "SQLite-first demo baseline"},
        headers=auth_headers,
    )
    assert update_response.status_code == 200
    assert update_response.json()["data"]["name"] == "Contract Review Workspace"
    assert update_response.json()["data"]["document_count"] == 2

    delete_response = client.delete(f"/api/v1/projects/{project_id}", headers=auth_headers)
    assert delete_response.status_code == 204

    missing_response = client.get(f"/api/v1/projects/{project_id}", headers=auth_headers)
    assert missing_response.status_code == 404


def test_delete_project_removes_compare_runs_without_nulling_required_foreign_keys(
    client,
    auth_headers,
    session_factory,
):
    create_response = client.post(
        "/api/v1/projects",
        json={"name": "Deletion Regression", "description": "Project with compare history"},
        headers=auth_headers,
    )
    assert create_response.status_code == 201
    project_id = create_response.json()["data"]["id"]

    with session_factory() as session:
        document = Document(
            project_id=project_id,
            title="Master Services Agreement",
            document_type="contract",
        )
        session.add(document)
        session.flush()

        source_version = DocumentVersion(
            document_id=document.id,
            version_label="v1",
            file_name="msa-v1.docx",
            file_path="uploads/msa-v1.docx",
            parse_status="parsed",
        )
        target_version = DocumentVersion(
            document_id=document.id,
            version_label="v2",
            file_name="msa-v2.docx",
            file_path="uploads/msa-v2.docx",
            parse_status="parsed",
        )
        session.add_all([source_version, target_version])
        session.flush()

        source_parse_run = DocumentParseRun(
            document_version_id=source_version.id,
            parser_version="test",
            status="parsed",
        )
        target_parse_run = DocumentParseRun(
            document_version_id=target_version.id,
            parser_version="test",
            status="parsed",
        )
        session.add_all([source_parse_run, target_parse_run])
        session.flush()
        source_version.active_parse_run_id = source_parse_run.id
        target_version.active_parse_run_id = target_parse_run.id

        compare_run = CompareRun(
            source_version_id=source_version.id,
            target_version_id=target_version.id,
            source_parse_run_id=source_parse_run.id,
            target_parse_run_id=target_parse_run.id,
            compare_status="completed",
        )
        session.add(compare_run)
        session.commit()
        compare_run_id = compare_run.id

    delete_response = client.delete(f"/api/v1/projects/{project_id}", headers=auth_headers)
    assert delete_response.status_code == 204

    with session_factory() as session:
        assert session.get(Project, project_id) is None
        assert session.get(CompareRun, compare_run_id) is None


def test_project_member_crud_flow(client, seeded_users, auth_headers, add_project_member_for_test):
    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Review Workspace", "description": "Members demo"},
        headers=auth_headers,
    )
    project_id = project_response.json()["data"]["id"]

    member_id = add_project_member_for_test(project_id, seeded_users[0].id, role="owner")

    list_response = client.get(f"/api/v1/projects/{project_id}/members", headers=auth_headers)
    assert list_response.status_code == 200
    assert len(list_response.json()["data"]) == 2

    update_response = client.patch(
        f"/api/v1/projects/{project_id}/members/{member_id}",
        json={"role": "reviewer"},
        headers=auth_headers,
    )
    assert update_response.status_code == 200
    assert update_response.json()["data"]["role"] == "reviewer"

    delete_response = client.delete(
        f"/api/v1/projects/{project_id}/members/{member_id}",
        headers=auth_headers,
    )
    assert delete_response.status_code == 204

    list_after_delete = client.get(f"/api/v1/projects/{project_id}/members", headers=auth_headers)
    assert list_after_delete.status_code == 200
    remaining_members = list_after_delete.json()["data"]
    assert len(remaining_members) == 1
    assert remaining_members[0]["role"] == "owner"


def test_projects_are_scoped_to_membership_and_creator_is_added_as_owner(
    client,
    auth_headers,
    register_user,
    add_project_member_for_test,
):
    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Scoped Project", "description": "Authorization coverage"},
        headers=auth_headers,
    )
    assert project_response.status_code == 201
    project_id = project_response.json()["data"]["id"]

    me_response = client.get("/api/v1/auth/me", headers=auth_headers)
    assert me_response.status_code == 200
    creator_user_id = me_response.json()["data"]["id"]

    members_response = client.get(f"/api/v1/projects/{project_id}/members", headers=auth_headers)
    assert members_response.status_code == 200
    payload = members_response.json()["data"]
    assert len(payload) == 1
    assert payload[0]["project_id"] == project_id
    assert payload[0]["user_id"] == creator_user_id
    assert payload[0]["role"] == "owner"
    assert payload[0]["user_display_name"] == "Week 7 Tester"
    assert payload[0]["user_email"] == "week7@example.com"

    outsider = register_user(email="outsider@example.com", display_name="Outsider")

    outsider_list_response = client.get("/api/v1/projects", headers=outsider["headers"])
    assert outsider_list_response.status_code == 200
    assert outsider_list_response.json()["data"] == []

    outsider_detail_response = client.get(f"/api/v1/projects/{project_id}", headers=outsider["headers"])
    assert outsider_detail_response.status_code == 404

    outsider_members_response = client.get(
        f"/api/v1/projects/{project_id}/members",
        headers=outsider["headers"],
    )
    assert outsider_members_response.status_code == 404

    add_project_member_for_test(project_id, outsider["user"]["id"], role="reviewer")

    outsider_list_after_join = client.get("/api/v1/projects", headers=outsider["headers"])
    assert outsider_list_after_join.status_code == 200
    assert [project["id"] for project in outsider_list_after_join.json()["data"]] == [project_id]


def test_project_members_without_owner_role_cannot_manage_project_or_members(
    client,
    auth_headers,
    register_user,
    add_project_member_for_test,
):
    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Role Boundary", "description": "Only owners can administer"},
        headers=auth_headers,
    )
    assert project_response.status_code == 201
    project_id = project_response.json()["data"]["id"]

    reviewer = register_user(email="reviewer@example.com", display_name="Reviewer")
    other_user = register_user(email="other@example.com", display_name="Other User")

    reviewer_member_id = add_project_member_for_test(project_id, reviewer["user"]["id"], role="reviewer")

    invite_response = client.post(
        f"/api/v1/projects/{project_id}/members",
        json={"user_email": "pending-reviewer@example.com", "role": "reviewer"},
        headers=auth_headers,
    )
    assert invite_response.status_code == 201
    invitation_id = invite_response.json()["data"]["invitation"]["id"]

    update_project_response = client.patch(
        f"/api/v1/projects/{project_id}",
        json={"name": "Reviewer Rename"},
        headers=reviewer["headers"],
    )
    assert update_project_response.status_code == 403

    delete_project_response = client.delete(f"/api/v1/projects/{project_id}", headers=reviewer["headers"])
    assert delete_project_response.status_code == 403

    create_member_response = client.post(
        f"/api/v1/projects/{project_id}/members",
        json={"user_email": other_user["user"]["email"], "role": "reviewer"},
        headers=reviewer["headers"],
    )
    assert create_member_response.status_code == 403

    update_member_response = client.patch(
        f"/api/v1/projects/{project_id}/members/{reviewer_member_id}",
        json={"role": "owner"},
        headers=reviewer["headers"],
    )
    assert update_member_response.status_code == 403

    delete_member_response = client.delete(
        f"/api/v1/projects/{project_id}/members/{reviewer_member_id}",
        headers=reviewer["headers"],
    )
    assert delete_member_response.status_code == 403

    revoke_invitation_response = client.delete(
        f"/api/v1/projects/{project_id}/invitations/{invitation_id}",
        headers=reviewer["headers"],
    )
    assert revoke_invitation_response.status_code == 403


def test_project_membership_keeps_at_least_one_owner(
    client,
    auth_headers,
    register_user,
    add_project_member_for_test,
):
    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Owner Guard", "description": "Owner role cannot disappear"},
        headers=auth_headers,
    )
    assert project_response.status_code == 201
    project_id = project_response.json()["data"]["id"]

    members_response = client.get(f"/api/v1/projects/{project_id}/members", headers=auth_headers)
    assert members_response.status_code == 200
    owner_member_id = members_response.json()["data"][0]["id"]

    demote_response = client.patch(
        f"/api/v1/projects/{project_id}/members/{owner_member_id}",
        json={"role": "reviewer"},
        headers=auth_headers,
    )
    assert demote_response.status_code == 409

    delete_response = client.delete(
        f"/api/v1/projects/{project_id}/members/{owner_member_id}",
        headers=auth_headers,
    )
    assert delete_response.status_code == 409

    co_owner = register_user(email="co-owner@example.com", display_name="Co Owner")
    add_project_member_for_test(project_id, co_owner["user"]["id"], role="owner")

    delete_with_replacement_response = client.delete(
        f"/api/v1/projects/{project_id}/members/{owner_member_id}",
        headers=auth_headers,
    )
    assert delete_with_replacement_response.status_code == 204


def test_create_project_member_creates_pending_invitation_for_unverified_email(
    client,
    auth_headers,
    monkeypatch,
    register_user,
):
    from app.services import auth as auth_service

    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Invite Scope", "description": "Registered users only"},
        headers=auth_headers,
    )
    project_id = project_response.json()["data"]["id"]

    invite_response = client.post(
        f"/api/v1/projects/{project_id}/members",
        json={
            "user_email": "future-user@example.com",
            "user_display_name": "Future User",
            "role": "reviewer",
        },
        headers=auth_headers,
    )
    assert invite_response.status_code == 201
    invite_payload = invite_response.json()["data"]
    assert invite_payload["result_type"] == "invitation_created"
    assert invite_payload["member"] is None
    assert invite_payload["invitation"]["email"] == "future-user@example.com"
    assert invite_payload["invitation"]["status"] == "pending"

    list_invitations_response = client.get(
        f"/api/v1/projects/{project_id}/invitations",
        headers=auth_headers,
    )
    assert list_invitations_response.status_code == 200
    invitations = list_invitations_response.json()["data"]
    assert len(invitations) == 1
    invitation_id = invitations[0]["id"]
    assert invitations[0]["email"] == "future-user@example.com"

    unverified_user = register_user(email="existing-reviewer@example.com", display_name="Existing Reviewer")

    add_unverified_user_response = client.post(
        f"/api/v1/projects/{project_id}/members",
        json={
            "user_email": unverified_user["user"]["email"],
            "role": "reviewer",
        },
        headers=auth_headers,
    )
    assert add_unverified_user_response.status_code == 201
    unverified_user_payload = add_unverified_user_response.json()["data"]
    assert unverified_user_payload["result_type"] == "invitation_created"
    assert unverified_user_payload["member"] is None
    assert unverified_user_payload["invitation"]["email"] == "existing-reviewer@example.com"
    unverified_invitation_id = unverified_user_payload["invitation"]["id"]

    monkeypatch.setattr(
        auth_service,
        "verify_google_credential",
        lambda credential: {
            "sub": "google-sub-existing-reviewer",
            "email": "verified-reviewer@example.com",
            "email_verified": True,
            "name": "Verified Reviewer",
        },
        raising=False,
    )
    known_user_response = client.post("/api/v1/auth/google", json={"credential": "valid-token"})
    assert known_user_response.status_code == 200
    known_user = known_user_response.json()["data"]["user"]

    add_known_user_response = client.post(
        f"/api/v1/projects/{project_id}/members",
        json={
            "user_email": known_user["email"],
            "role": "reviewer",
        },
        headers=auth_headers,
    )
    assert add_known_user_response.status_code == 201
    known_user_payload = add_known_user_response.json()["data"]
    assert known_user_payload["result_type"] == "invitation_created"
    assert known_user_payload["invitation"]["email"] == "verified-reviewer@example.com"
    assert known_user_payload["member"] is None

    revoke_response = client.delete(
        f"/api/v1/projects/{project_id}/invitations/{invitation_id}",
        headers=auth_headers,
    )
    assert revoke_response.status_code == 204

    list_after_revoke_response = client.get(
        f"/api/v1/projects/{project_id}/invitations",
        headers=auth_headers,
    )
    assert list_after_revoke_response.status_code == 200
    leftover_ids = [invitation["id"] for invitation in list_after_revoke_response.json()["data"]]
    assert sorted(leftover_ids) == sorted([unverified_invitation_id, known_user_payload["invitation"]["id"]])


def test_inviting_unverified_user_does_not_create_project_invite_notification(
    client,
    auth_headers,
    register_user,
    monkeypatch,
):
    from app.services import auth as auth_service

    unverified_attacker = register_user(
        email="pre-registered-victim@example.com",
        display_name="Pre-Registered Attacker",
    )

    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Confidential M&A Target", "description": "Secret deal workspace"},
        headers=auth_headers,
    )
    assert project_response.status_code == 201
    project_id = project_response.json()["data"]["id"]

    invite_response = client.post(
        f"/api/v1/projects/{project_id}/members",
        json={"user_email": "pre-registered-victim@example.com", "role": "reviewer"},
        headers=auth_headers,
    )
    assert invite_response.status_code == 201

    attacker_notifications = client.get(
        "/api/v1/notifications",
        headers=unverified_attacker["headers"],
    )
    assert attacker_notifications.status_code == 200
    assert attacker_notifications.json()["data"]["items"] == []
    assert attacker_notifications.json()["data"]["unread_count"] == 0

    monkeypatch.setattr(
        auth_service,
        "verify_google_credential",
        lambda credential: {
            "sub": "google-sub-verified-notif",
            "email": "verified-notif@example.com",
            "email_verified": True,
            "name": "Verified User",
        },
        raising=False,
    )
    google_login = client.post("/api/v1/auth/google", json={"credential": "valid-token"})
    assert google_login.status_code == 200
    client.cookies.clear()

    verified_invite = client.post(
        f"/api/v1/projects/{project_id}/members",
        json={"user_email": "verified-notif@example.com", "role": "reviewer"},
        headers=auth_headers,
    )
    assert verified_invite.status_code == 201

    google_relogin = client.post("/api/v1/auth/google", json={"credential": "valid-token"})
    assert google_relogin.status_code == 200
    verified_notifications = client.get("/api/v1/notifications")
    assert verified_notifications.status_code == 200
    assert verified_notifications.json()["data"]["unread_count"] == 1
    assert len(verified_notifications.json()["data"]["items"]) == 1
    assert verified_notifications.json()["data"]["items"][0]["project_name"] == "Confidential M&A Target"


def test_public_member_add_rejects_user_id_and_cannot_enumerate_users(client, auth_headers, register_user):
    project_response = client.post(
        "/api/v1/projects",
        json={"name": "No User Enumeration", "description": "Reject user_id member add"},
        headers=auth_headers,
    )
    assert project_response.status_code == 201
    project_id = project_response.json()["data"]["id"]

    outsider = register_user(email="outsider-enum@example.com", display_name="Outsider Enum")

    add_by_user_id = client.post(
        f"/api/v1/projects/{project_id}/members",
        json={"user_id": outsider["user"]["id"], "role": "reviewer"},
        headers=auth_headers,
    )
    assert add_by_user_id.status_code == 422
    assert outsider["user"]["email"] not in add_by_user_id.text

    add_with_smuggled_user_id = client.post(
        f"/api/v1/projects/{project_id}/members",
        json={
            "user_id": outsider["user"]["id"],
            "user_email": outsider["user"]["email"],
            "role": "reviewer",
        },
        headers=auth_headers,
    )
    assert add_with_smuggled_user_id.status_code == 422

    add_missing_user_id = client.post(
        f"/api/v1/projects/{project_id}/members",
        json={"user_id": 999999, "role": "reviewer"},
        headers=auth_headers,
    )
    assert add_missing_user_id.status_code == 422

    assert client.get("/api/v1/projects", headers=outsider["headers"]).json()["data"] == []
    assert client.get("/api/v1/notifications", headers=outsider["headers"]).json()["data"]["items"] == []
    members_response = client.get(f"/api/v1/projects/{project_id}/members", headers=auth_headers)
    assert len(members_response.json()["data"]) == 1


def test_admin_cannot_promote_self_to_owner_or_modify_or_remove_owner(
    client,
    auth_headers,
    register_user,
    seeded_users,
    add_project_member_for_test,
):
    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Owner Hierarchy", "description": "Admins cannot touch owners"},
        headers=auth_headers,
    )
    assert project_response.status_code == 201
    project_id = project_response.json()["data"]["id"]

    owner_member_id = client.get(f"/api/v1/projects/{project_id}/members", headers=auth_headers).json()["data"][0]["id"]
    admin_user = register_user(email="project-admin@example.com", display_name="Project Admin")
    reviewer_user = register_user(email="project-reviewer@example.com", display_name="Project Reviewer")

    admin_member_id = add_project_member_for_test(project_id, admin_user["user"]["id"], role="admin")
    reviewer_member_id = add_project_member_for_test(project_id, reviewer_user["user"]["id"], role="reviewer")
    co_owner_member_id = add_project_member_for_test(project_id, seeded_users[0].id, role="owner")

    promote_self = client.patch(
        f"/api/v1/projects/{project_id}/members/{admin_member_id}",
        json={"role": "owner"},
        headers=admin_user["headers"],
    )
    assert promote_self.status_code == 403

    promote_other = client.patch(
        f"/api/v1/projects/{project_id}/members/{reviewer_member_id}",
        json={"role": "owner"},
        headers=admin_user["headers"],
    )
    assert promote_other.status_code == 403

    invite_owner = client.post(
        f"/api/v1/projects/{project_id}/members",
        json={"user_email": "invite-owner@example.com", "role": "owner"},
        headers=admin_user["headers"],
    )
    assert invite_owner.status_code == 422

    demote_owner = client.patch(
        f"/api/v1/projects/{project_id}/members/{owner_member_id}",
        json={"role": "viewer"},
        headers=admin_user["headers"],
    )
    assert demote_owner.status_code == 403

    delete_owner = client.delete(
        f"/api/v1/projects/{project_id}/members/{owner_member_id}",
        headers=admin_user["headers"],
    )
    assert delete_owner.status_code == 403

    delete_co_owner = client.delete(
        f"/api/v1/projects/{project_id}/members/{co_owner_member_id}",
        headers=admin_user["headers"],
    )
    assert delete_co_owner.status_code == 403

    update_reviewer = client.patch(
        f"/api/v1/projects/{project_id}/members/{reviewer_member_id}",
        json={"role": "editor"},
        headers=admin_user["headers"],
    )
    assert update_reviewer.status_code == 200
    assert update_reviewer.json()["data"]["role"] == "editor"


def test_admin_cannot_delete_project(client, auth_headers, register_user, add_project_member_for_test):
    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Owner Only Delete", "description": "Admin cannot delete project"},
        headers=auth_headers,
    )
    assert project_response.status_code == 201
    project_id = project_response.json()["data"]["id"]

    admin_user = register_user(email="admin-delete@example.com", display_name="Admin Delete")
    add_project_member_for_test(project_id, admin_user["user"]["id"], role="admin")

    admin_delete = client.delete(f"/api/v1/projects/{project_id}", headers=admin_user["headers"])
    assert admin_delete.status_code == 403

    still_exists = client.get(f"/api/v1/projects/{project_id}", headers=auth_headers)
    assert still_exists.status_code == 200

    owner_delete = client.delete(f"/api/v1/projects/{project_id}", headers=auth_headers)
    assert owner_delete.status_code == 204


def test_member_role_rejects_arbitrary_or_whitespace_strings(
    client,
    auth_headers,
    register_user,
    add_project_member_for_test,
):
    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Role Validation", "description": "Strict role literals"},
        headers=auth_headers,
    )
    assert project_response.status_code == 201
    project_id = project_response.json()["data"]["id"]

    member_user = register_user(email="role-target@example.com", display_name="Role Target")
    member_id = add_project_member_for_test(project_id, member_user["user"]["id"], role="reviewer")

    for bad_role in ("superadmin", " owner "):
        create_response = client.post(
            f"/api/v1/projects/{project_id}/members",
            json={"user_email": f"bad-{bad_role.strip()}@example.com", "role": bad_role},
            headers=auth_headers,
        )
        assert create_response.status_code == 422

        patch_response = client.patch(
            f"/api/v1/projects/{project_id}/members/{member_id}",
            json={"role": bad_role},
            headers=auth_headers,
        )
        assert patch_response.status_code == 422

    invalid_email_response = client.post(
        f"/api/v1/projects/{project_id}/members",
        json={"user_email": "not-an-email", "role": "reviewer"},
        headers=auth_headers,
    )
    assert invalid_email_response.status_code == 422


def test_legacy_whitespace_owner_role_can_no_longer_be_stored(
    client,
    auth_headers,
    register_user,
    add_project_member_for_test,
):
    # Migration m7n8o9p0q1r2 trims legacy padded roles such as " owner ", and the
    # ck_project_members_role CHECK constraint stops new ones from being written.
    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Whitespace Owner", "description": "Padded roles are rejected"},
        headers=auth_headers,
    )
    assert project_response.status_code == 201
    project_id = project_response.json()["data"]["id"]

    padded_owner = register_user(email="padded-owner@example.com", display_name="Padded Owner")
    with pytest.raises(IntegrityError):
        add_project_member_for_test(project_id, padded_owner["user"]["id"], role=" owner ")

    original_owner_member_id = client.get(
        f"/api/v1/projects/{project_id}/members",
        headers=auth_headers,
    ).json()["data"][0]["id"]
    delete_original = client.delete(
        f"/api/v1/projects/{project_id}/members/{original_owner_member_id}",
        headers=auth_headers,
    )
    assert delete_original.status_code == 409


def test_project_schemas_enforce_varchar_max_lengths_and_patch_null_guard(client, auth_headers):
    for payload in (
        {"name": "p" * 256},
        {"name": "Valid Project", "description": "d" * 1001},
    ):
        response = client.post("/api/v1/projects", json=payload, headers=auth_headers)
        assert response.status_code == 422

    create_response = client.post(
        "/api/v1/projects",
        json={"name": "p" * 255, "description": "d" * 1000},
        headers=auth_headers,
    )
    assert create_response.status_code == 201
    project_id = create_response.json()["data"]["id"]

    for payload in (
        {"name": "p" * 256},
        {"description": "d" * 1001},
        {"name": None},
    ):
        patch_response = client.patch(
            f"/api/v1/projects/{project_id}",
            json=payload,
            headers=auth_headers,
        )
        assert patch_response.status_code == 422

    partial_patch = client.patch(
        f"/api/v1/projects/{project_id}",
        json={"description": "Short project description"},
        headers=auth_headers,
    )
    assert partial_patch.status_code == 200
    assert partial_patch.json()["data"]["name"] == "p" * 255
    assert partial_patch.json()["data"]["description"] == "Short project description"


def test_list_project_members_query_count_is_constant(
    client,
    auth_headers,
    add_project_member_for_test,
    session_factory,
):
    from sqlalchemy import event

    from app.core.security import build_demo_password_hash
    from app.models import User
    from app.schemas.project_invitation import ProjectInvitationRead
    from app.schemas.project_member import ProjectMemberRead
    from app.services import notifications as notification_service
    from app.services import project_invitations as project_invitation_service
    from app.services import projects as project_service

    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Member Query Count Project", "description": "Eager load members"},
        headers=auth_headers,
    )
    assert project_response.status_code == 201
    project_id = project_response.json()["data"]["id"]

    with session_factory() as seed_session:
        password_hash = build_demo_password_hash()
        extra_users = [
            User(
                email=f"member-qc-{idx}@example.com",
                display_name=f"Member {idx}",
                password_hash=password_hash,
            )
            for idx in range(4)
        ]
        seed_session.add_all(extra_users)
        seed_session.commit()
        extra_user_ids = [user.id for user in extra_users]

    for idx, user_id in enumerate(extra_user_ids):
        add_project_member_for_test(project_id, user_id, role="reviewer")
        invite_resp = client.post(
            f"/api/v1/projects/{project_id}/members",
            json={"user_email": f"pending-qc-{idx}@example.com", "role": "reviewer"},
            headers=auth_headers,
        )
        assert invite_resp.status_code == 201

    engine = session_factory.kw["bind"]

    def count_queries(fn):
        queries: list[str] = []

        def _before_cursor_execute(conn, cursor, statement, parameters, context, executemany):
            queries.append(statement)

        event.listen(engine, "before_cursor_execute", _before_cursor_execute)
        try:
            result = fn()
        finally:
            event.remove(engine, "before_cursor_execute", _before_cursor_execute)
        return result, queries

    with session_factory() as session:
        members, member_queries = count_queries(
            lambda: [
                ProjectMemberRead.model_validate(member).model_dump(mode="json")
                for member in project_service.list_project_members(session, project_id)
            ]
        )
    assert len(members) == 5
    assert all(member["user_email"] and member["user_display_name"] for member in members)
    assert len(member_queries) <= 2

    with session_factory() as session:
        invitations, invite_queries = count_queries(
            lambda: [
                ProjectInvitationRead.model_validate(inv).model_dump(mode="json")
                for inv in project_invitation_service.list_project_invitations(session, project_id)
            ]
        )
    assert len(invitations) == 4
    assert all(inv["project_name"] == "Member Query Count Project" for inv in invitations)
    assert len(invite_queries) <= 2

    for idx in range(1, 5):
        other_project = client.post(
            "/api/v1/projects",
            json={"name": f"Invite Project {idx}", "description": "Pending email invites"},
            headers=auth_headers,
        ).json()["data"]
        resp = client.post(
            f"/api/v1/projects/{other_project['id']}/members",
            json={"user_email": "pending-qc-0@example.com", "role": "reviewer"},
            headers=auth_headers,
        )
        assert resp.status_code == 201

    with session_factory() as session:
        pending_for_email, pending_queries = count_queries(
            lambda: [
                ProjectInvitationRead.model_validate(inv).model_dump(mode="json")
                for inv in project_invitation_service.list_pending_invitations_for_email(
                    session,
                    "pending-qc-0@example.com",
                )
            ]
        )
    assert len(pending_for_email) == 5
    assert len(pending_queries) <= 2

    with session_factory() as session:
        flush_calls = 0
        orig_flush = session.flush

        def spy_flush(*args, **kwargs):
            nonlocal flush_calls
            flush_calls += 1
            return orig_flush(*args, **kwargs)

        session.flush = spy_flush  # type: ignore[method-assign]
        notifications, notif_queries = count_queries(
            lambda: notification_service.notify_project_members(
                session,
                project_id=project_id,
                actor_user_id=members[0]["user_id"],
                notification_type="document_uploaded",
                title="Batch notice",
            )
        )
        session.commit()
    assert len(notifications) == 4
    assert flush_calls == 1
    assert len([q for q in notif_queries if q.lstrip().upper().startswith("SELECT")]) == 1



def _invite_email(client, headers, project_id: int, email: str, role: str = "reviewer") -> dict:
    response = client.post(
        f"/api/v1/projects/{project_id}/members",
        json={"user_email": email, "role": role},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]


def _accept_invitation(client, headers, invitation_id: int, invite_token: str | None):
    body = {"invite_token": invite_token} if invite_token is not None else None
    return client.post(
        f"/api/v1/auth/project-invitations/{invitation_id}/accept",
        json=body,
        headers=headers,
    )


def test_regenerated_invite_link_replaces_previous_token(client, register_user):
    owner = register_user(email="link-owner@example.com")
    project_id = client.post("/api/v1/projects", json={"name": "Link Project"}, headers=owner["headers"]).json()["data"]["id"]
    invite = _invite_email(client, owner["headers"], project_id, "link-invitee@example.com")
    invitation_id = invite["invitation"]["id"]
    original_token = invite["invite_token"]

    link_response = client.post(
        f"/api/v1/projects/{project_id}/invitations/{invitation_id}/link",
        headers=owner["headers"],
    )
    assert link_response.status_code == 200, link_response.text
    link_payload = link_response.json()["data"]
    assert link_payload["invitation"]["id"] == invitation_id
    assert link_payload["invitation"]["email"] == "link-invitee@example.com"
    new_token = link_payload["invite_token"]
    assert new_token and new_token != original_token

    invitee = register_user(email="link-invitee@example.com")
    assert _accept_invitation(client, invitee["headers"], invitation_id, original_token).status_code == 404
    accepted = _accept_invitation(client, invitee["headers"], invitation_id, new_token)
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["data"]["member"]["project_id"] == project_id


def test_regenerate_invite_link_makes_legacy_tokenless_invitation_usable(
    client,
    register_user,
    session_factory,
):
    from app.models import ProjectInvitation

    owner = register_user(email="legacy-owner@example.com")
    project_id = client.post("/api/v1/projects", json={"name": "Legacy"}, headers=owner["headers"]).json()["data"]["id"]
    invite = _invite_email(client, owner["headers"], project_id, "legacy-invitee@example.com")
    invitation_id = invite["invitation"]["id"]
    with session_factory() as session:
        # Invitations created before the invite-token migration have no stored hash.
        session.get(ProjectInvitation, invitation_id).invite_token_hash = None
        session.commit()

    invitee = register_user(email="legacy-invitee@example.com")
    assert _accept_invitation(client, invitee["headers"], invitation_id, invite["invite_token"]).status_code == 404

    new_token = client.post(
        f"/api/v1/projects/{project_id}/invitations/{invitation_id}/link",
        headers=owner["headers"],
    ).json()["data"]["invite_token"]
    assert _accept_invitation(client, invitee["headers"], invitation_id, new_token).status_code == 200


def test_regenerate_invite_link_requires_project_admin(client, register_user, add_project_member_for_test):
    owner = register_user(email="guard-owner@example.com")
    reviewer = register_user(email="guard-reviewer@example.com")
    outsider = register_user(email="guard-outsider@example.com")
    project_id = client.post("/api/v1/projects", json={"name": "Guarded"}, headers=owner["headers"]).json()["data"]["id"]
    add_project_member_for_test(project_id, reviewer["user"]["id"], "reviewer")
    invitation_id = _invite_email(client, owner["headers"], project_id, "guard-invitee@example.com")["invitation"]["id"]
    path = f"/api/v1/projects/{project_id}/invitations/{invitation_id}/link"

    assert client.post(path, headers=reviewer["headers"]).status_code == 403
    assert client.post(path, headers=outsider["headers"]).status_code == 404


def test_regenerate_invite_link_rejects_non_pending_invitation(client, register_user):
    owner = register_user(email="revoked-owner@example.com")
    project_id = client.post("/api/v1/projects", json={"name": "Revoked"}, headers=owner["headers"]).json()["data"]["id"]
    invitation_id = _invite_email(client, owner["headers"], project_id, "revoked-invitee@example.com")["invitation"]["id"]
    revoke = client.delete(f"/api/v1/projects/{project_id}/invitations/{invitation_id}", headers=owner["headers"])
    assert revoke.status_code == 204

    link_response = client.post(
        f"/api/v1/projects/{project_id}/invitations/{invitation_id}/link",
        headers=owner["headers"],
    )
    assert link_response.status_code == 404


def test_invitation_expiry_blocks_accept_hides_from_my_invitations_and_exposes_admin_fields(
    client,
    register_user,
    session_factory,
):
    from datetime import UTC, datetime, timedelta
    from app.models import ProjectInvitation, User

    owner = register_user(email="expiry-owner@example.com")
    invitee = register_user(email="expiry-invitee@example.com")
    outsider = register_user(email="expiry-outsider@example.com")
    project_id = client.post("/api/v1/projects", json={"name": "Expiry Project"}, headers=owner["headers"]).json()["data"]["id"]

    invite = _invite_email(client, owner["headers"], project_id, "expiry-invitee@example.com")
    invitation_id = invite["invitation"]["id"]
    invite_token = invite["invite_token"]
    assert invite["invitation"]["expires_at"] is not None
    assert invite["invitation"]["is_expired"] is False

    # Mark invitee email verified so my-invitations returns pending invitations
    with session_factory() as session:
        user_row = session.get(User, invitee["user"]["id"])
        user_row.email_verified = True
        session.commit()

    active_my_inv = client.get("/api/v1/auth/my-invitations", headers=invitee["headers"])
    assert active_my_inv.status_code == 200
    assert [inv["id"] for inv in active_my_inv.json()["data"]] == [invitation_id]

    # Expire the invitation in the database
    with session_factory() as session:
        inv_row = session.get(ProjectInvitation, invitation_id)
        inv_row.expires_at = datetime.now(UTC) - timedelta(hours=1)
        session.commit()

    # Admin list still shows it with is_expired=True
    admin_list = client.get(f"/api/v1/projects/{project_id}/invitations", headers=owner["headers"])
    assert admin_list.status_code == 200
    assert len(admin_list.json()["data"]) == 1
    assert admin_list.json()["data"][0]["is_expired"] is True
    assert admin_list.json()["data"][0]["expires_at"] is not None

    # Expired invitation is excluded from my-invitations
    expired_my_inv = client.get("/api/v1/auth/my-invitations", headers=invitee["headers"])
    assert expired_my_inv.status_code == 200
    assert expired_my_inv.json()["data"] == []

    # Verified invitee accepting expired invitation -> 410
    accept_verified = client.post(
        f"/api/v1/auth/project-invitations/{invitation_id}/accept",
        headers=invitee["headers"],
    )
    assert accept_verified.status_code == 410
    assert accept_verified.json()["detail"] == "Invitation has expired"

    # Unverified invitee with valid token accepting/declining expired invitation -> 410
    with session_factory() as session:
        user_row = session.get(User, invitee["user"]["id"])
        user_row.email_verified = False
        session.commit()

    accept_with_token = _accept_invitation(client, invitee["headers"], invitation_id, invite_token)
    assert accept_with_token.status_code == 410
    assert accept_with_token.json()["detail"] == "Invitation has expired"

    decline_with_token = client.post(
        f"/api/v1/auth/project-invitations/{invitation_id}/decline",
        json={"invite_token": invite_token},
        headers=invitee["headers"],
    )
    assert decline_with_token.status_code == 410
    assert decline_with_token.json()["detail"] == "Invitation has expired"

    # Outsider still receives 404 (no existence leak)
    outsider_accept = _accept_invitation(client, outsider["headers"], invitation_id, invite_token)
    assert outsider_accept.status_code == 404


def test_rotate_link_extends_expired_invitation_and_allows_accept(client, register_user, session_factory):
    from datetime import UTC, datetime, timedelta
    from app.models import ProjectInvitation

    owner = register_user(email="rotate-exp-owner@example.com")
    invitee = register_user(email="rotate-exp-invitee@example.com")
    project_id = client.post("/api/v1/projects", json={"name": "Rotate Expiry"}, headers=owner["headers"]).json()["data"]["id"]

    invite = _invite_email(client, owner["headers"], project_id, "rotate-exp-invitee@example.com")
    invitation_id = invite["invitation"]["id"]

    with session_factory() as session:
        inv_row = session.get(ProjectInvitation, invitation_id)
        inv_row.expires_at = datetime.now(UTC) - timedelta(days=1)
        session.commit()

    rotated = client.post(
        f"/api/v1/projects/{project_id}/invitations/{invitation_id}/link",
        headers=owner["headers"],
    )
    assert rotated.status_code == 200, rotated.text
    rotated_data = rotated.json()["data"]
    assert rotated_data["invitation"]["is_expired"] is False
    new_token = rotated_data["invite_token"]

    accepted = _accept_invitation(client, invitee["headers"], invitation_id, new_token)
    assert accepted.status_code == 200, accepted.text


def test_reinviting_expired_pending_email_refreshes_existing_invitation(client, register_user, session_factory):
    from datetime import UTC, datetime, timedelta
    from app.models import ProjectInvitation

    owner = register_user(email="reinvite-owner@example.com")
    invitee = register_user(email="reinvite-target@example.com")
    project_id = client.post("/api/v1/projects", json={"name": "Reinvite Expiry"}, headers=owner["headers"]).json()["data"]["id"]

    first_invite = _invite_email(client, owner["headers"], project_id, "reinvite-target@example.com", role="viewer")
    invitation_id = first_invite["invitation"]["id"]

    with session_factory() as session:
        inv_row = session.get(ProjectInvitation, invitation_id)
        inv_row.expires_at = datetime.now(UTC) - timedelta(hours=2)
        session.commit()

    refreshed = client.post(
        f"/api/v1/projects/{project_id}/members",
        json={"user_email": "reinvite-target@example.com", "role": "editor"},
        headers=owner["headers"],
    )
    assert refreshed.status_code == 201, refreshed.text
    refreshed_data = refreshed.json()["data"]
    assert refreshed_data["invitation"]["id"] == invitation_id
    assert refreshed_data["invitation"]["role"] == "editor"
    assert refreshed_data["invitation"]["is_expired"] is False

    accepted = _accept_invitation(client, invitee["headers"], invitation_id, refreshed_data["invite_token"])
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["data"]["member"]["role"] == "editor"
