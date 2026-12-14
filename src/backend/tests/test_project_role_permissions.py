"""Per-action project role enforcement (viewer < reviewer < editor < admin < owner)."""

import pytest
from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError

from app.models import ProjectInvitation, ProjectMember
from app.services import project_access as project_access_service
from tests.test_change_items_api import _compare_run_setup_for_change_item, _create_change_item


def _create_project_with_document(client, auth_headers) -> tuple[int, int]:
    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Role Matrix", "description": "Role enforcement coverage"},
        headers=auth_headers,
    )
    assert project_response.status_code == 201
    project_id = project_response.json()["data"]["id"]

    document_response = client.post(
        f"/api/v1/projects/{project_id}/documents",
        json={"title": "Role Matrix Spec", "document_type": "SPEC"},
        headers=auth_headers,
    )
    assert document_response.status_code == 201
    return project_id, document_response.json()["data"]["id"]


def _member(register_user, add_project_member_for_test, project_id: int, role: str) -> dict:
    user = register_user(email=f"{role}-member@example.com", display_name=f"{role.title()} Member")
    add_project_member_for_test(project_id, user["user"]["id"], role=role)
    return user["headers"]


def test_viewer_can_read_but_cannot_create_edit_or_delete_content(
    client, auth_headers, register_user, add_project_member_for_test
):
    project_id, document_id = _create_project_with_document(client, auth_headers)
    viewer_headers = _member(register_user, add_project_member_for_test, project_id, "viewer")

    assert client.get(f"/api/v1/projects/{project_id}", headers=viewer_headers).status_code == 200
    assert client.get(f"/api/v1/projects/{project_id}/documents", headers=viewer_headers).status_code == 200
    assert client.get(f"/api/v1/documents/{document_id}", headers=viewer_headers).status_code == 200

    blocked = [
        client.post(
            f"/api/v1/projects/{project_id}/documents",
            json={"title": "Viewer Doc", "document_type": "SPEC"},
            headers=viewer_headers,
        ),
        client.patch(f"/api/v1/documents/{document_id}", json={"title": "Viewer Rename"}, headers=viewer_headers),
        client.delete(f"/api/v1/documents/{document_id}", headers=viewer_headers),
        client.post(
            f"/api/v1/projects/{project_id}/requirements",
            json={"document_id": document_id, "requirement_code": "REQ-V-1", "title": "Viewer requirement"},
            headers=viewer_headers,
        ),
        client.post(
            f"/api/v1/projects/{project_id}/test-cases",
            json={"test_case_code": "TC-V-1", "title": "Viewer test case"},
            headers=viewer_headers,
        ),
    ]
    for response in blocked:
        assert response.status_code == 403, response.text
        assert "viewer" in response.json()["detail"]
        assert "editor" in response.json()["detail"]

    document_response = client.get(f"/api/v1/documents/{document_id}", headers=auth_headers)
    assert document_response.json()["data"]["title"] == "Role Matrix Spec"


def test_reviewer_cannot_edit_content(client, auth_headers, register_user, add_project_member_for_test):
    project_id, document_id = _create_project_with_document(client, auth_headers)
    reviewer_headers = _member(register_user, add_project_member_for_test, project_id, "reviewer")

    requirement_response = client.post(
        f"/api/v1/projects/{project_id}/requirements",
        json={"document_id": document_id, "requirement_code": "REQ-R-1", "title": "Reviewer requirement"},
        headers=reviewer_headers,
    )
    assert requirement_response.status_code == 403

    update_response = client.patch(
        f"/api/v1/documents/{document_id}",
        json={"title": "Reviewer Rename"},
        headers=reviewer_headers,
    )
    assert update_response.status_code == 403


def test_editor_can_manage_content_but_not_members(client, auth_headers, register_user, add_project_member_for_test):
    project_id, document_id = _create_project_with_document(client, auth_headers)
    editor_headers = _member(register_user, add_project_member_for_test, project_id, "editor")

    requirement_response = client.post(
        f"/api/v1/projects/{project_id}/requirements",
        json={"document_id": document_id, "requirement_code": "REQ-E-1", "title": "Editor requirement"},
        headers=editor_headers,
    )
    assert requirement_response.status_code == 201
    requirement_id = requirement_response.json()["data"]["id"]

    test_case_response = client.post(
        f"/api/v1/projects/{project_id}/test-cases",
        json={"test_case_code": "TC-E-1", "title": "Editor test case"},
        headers=editor_headers,
    )
    assert test_case_response.status_code == 201

    assert client.patch(
        f"/api/v1/documents/{document_id}", json={"title": "Editor Rename"}, headers=editor_headers
    ).status_code == 200
    assert client.delete(f"/api/v1/requirements/{requirement_id}", headers=editor_headers).status_code == 204

    invite_response = client.post(
        f"/api/v1/projects/{project_id}/members",
        json={"user_email": "someone-new@example.com", "role": "viewer"},
        headers=editor_headers,
    )
    assert invite_response.status_code == 403


def test_admin_can_manage_content_and_members(client, auth_headers, register_user, add_project_member_for_test):
    project_id, document_id = _create_project_with_document(client, auth_headers)
    admin_headers = _member(register_user, add_project_member_for_test, project_id, "admin")

    assert client.patch(
        f"/api/v1/documents/{document_id}", json={"title": "Admin Rename"}, headers=admin_headers
    ).status_code == 200

    invite_response = client.post(
        f"/api/v1/projects/{project_id}/members",
        json={"user_email": "admin-invitee@example.com", "role": "viewer"},
        headers=admin_headers,
    )
    assert invite_response.status_code == 201


def test_review_actions_require_reviewer_role(
    client, auth_headers, register_user, add_project_member_for_test, session_factory
):
    change_item_id = _create_change_item(client, auth_headers, session_factory)
    setup = _compare_run_setup_for_change_item(session_factory, change_item_id)
    project_response = client.get(f"/api/v1/documents/{setup['document_id']}", headers=auth_headers)
    project_id = project_response.json()["data"]["project_id"]

    viewer_headers = _member(register_user, add_project_member_for_test, project_id, "viewer")
    reviewer_headers = _member(register_user, add_project_member_for_test, project_id, "reviewer")

    assert client.get(f"/api/v1/change-items/{change_item_id}", headers=viewer_headers).status_code == 200
    assert client.patch(
        f"/api/v1/change-items/{change_item_id}", json={"review_status": "resolved"}, headers=viewer_headers
    ).status_code == 403
    assert client.post(
        f"/api/v1/change-items/{change_item_id}/comments", json={"content": "Viewer comment"}, headers=viewer_headers
    ).status_code == 403

    review_response = client.patch(
        f"/api/v1/change-items/{change_item_id}", json={"review_status": "resolved"}, headers=reviewer_headers
    )
    assert review_response.status_code == 200
    assert review_response.json()["data"]["review_status"] == "resolved"
    assert client.post(
        f"/api/v1/change-items/{change_item_id}/comments", json={"content": "Reviewer comment"}, headers=reviewer_headers
    ).status_code == 201

    # Starting a new comparison changes project content, so reviewers cannot do it.
    compare_response = client.post(
        f"/api/v1/documents/{setup['document_id']}/compare-runs",
        json={"source_version_id": setup["source_version_id"], "target_version_id": setup["target_version_id"]},
        headers=reviewer_headers,
    )
    assert compare_response.status_code == 403


def test_non_members_still_get_404_not_403(client, auth_headers, register_user):
    project_id, document_id = _create_project_with_document(client, auth_headers)
    outsider = register_user(email="outsider@example.com", display_name="Outsider")

    response = client.patch(
        f"/api/v1/documents/{document_id}", json={"title": "Outsider Rename"}, headers=outsider["headers"]
    )
    assert response.status_code == 404
    response = client.post(
        f"/api/v1/projects/{project_id}/test-cases",
        json={"test_case_code": "TC-O-1", "title": "Outsider test case"},
        headers=outsider["headers"],
    )
    assert response.status_code == 404


def test_list_project_invitations_requires_admin_or_owner(
    client, auth_headers, session_factory, add_project_member_for_test
):
    from app.core.security import create_access_token
    from app.models import User

    project_id, _ = _create_project_with_document(client, auth_headers)
    invite_response = client.post(
        f"/api/v1/projects/{project_id}/members",
        json={"user_email": "pending-invitee@example.com", "role": "reviewer"},
        headers=auth_headers,
    )
    assert invite_response.status_code == 201

    def _create_headers(email: str, display_name: str, role: str | None = None) -> dict[str, str]:
        with session_factory() as session:
            user = User(email=email, display_name=display_name, password_hash=None, is_active=True)
            session.add(user)
            session.commit()
            session.refresh(user)
            user_id = user.id
        if role is not None:
            add_project_member_for_test(project_id, user_id, role=role)
        return {"Authorization": f"Bearer {create_access_token(user_id, token_version=0)}"}

    viewer_headers = _create_headers("invite-viewer@example.com", "Viewer Member", role="viewer")
    reviewer_headers = _create_headers("invite-reviewer@example.com", "Reviewer Member", role="reviewer")
    editor_headers = _create_headers("invite-editor@example.com", "Editor Member", role="editor")
    admin_headers = _create_headers("invite-admin@example.com", "Admin Member", role="admin")
    outsider_headers = _create_headers("invite-outsider@example.com", "Invite Outsider", role=None)

    for member_headers in (viewer_headers, reviewer_headers, editor_headers):
        response = client.get(f"/api/v1/projects/{project_id}/invitations", headers=member_headers)
        assert response.status_code == 403, response.text
        assert response.json()["detail"] == "Project admin access required"

    for allowed_headers in (admin_headers, auth_headers):
        response = client.get(f"/api/v1/projects/{project_id}/invitations", headers=allowed_headers)
        assert response.status_code == 200, response.text
        assert [item["email"] for item in response.json()["data"]] == ["pending-invitee@example.com"]

    outsider_response = client.get(f"/api/v1/projects/{project_id}/invitations", headers=outsider_headers)
    assert outsider_response.status_code == 404


def test_project_responses_include_current_user_role(client, auth_headers, register_user, add_project_member_for_test):
    project_id, _ = _create_project_with_document(client, auth_headers)
    viewer_headers = _member(register_user, add_project_member_for_test, project_id, "viewer")

    owner_detail = client.get(f"/api/v1/projects/{project_id}", headers=auth_headers).json()["data"]
    assert owner_detail["current_user_role"] == "owner"

    viewer_detail = client.get(f"/api/v1/projects/{project_id}", headers=viewer_headers).json()["data"]
    assert viewer_detail["current_user_role"] == "viewer"

    viewer_list = client.get("/api/v1/projects", headers=viewer_headers).json()["data"]
    assert [(item["id"], item["current_user_role"]) for item in viewer_list] == [(project_id, "viewer")]

    created = client.post("/api/v1/projects", json={"name": "Fresh"}, headers=viewer_headers).json()["data"]
    assert created["current_user_role"] == "owner"


@pytest.mark.parametrize(
    ("role", "minimum_role", "allowed"),
    [
        ("viewer", "viewer", True),
        ("viewer", "reviewer", False),
        ("reviewer", "reviewer", True),
        ("reviewer", "editor", False),
        ("editor", "editor", True),
        ("admin", "editor", True),
        ("owner", "editor", True),
        (" Editor ", "editor", True),
    ],
)
def test_ensure_project_role_or_403_ranks_roles(session_factory, seeded_users, role, minimum_role, allowed):
    from app.models import Project

    with session_factory() as session:
        project = Project(name="Rank Check")
        session.add(project)
        session.flush()
        # Stored roles are normalized on write, so store the normalized form of the parametrized value.
        session.add(
            ProjectMember(
                project_id=project.id,
                user_id=seeded_users[1].id,
                role=project_access_service.normalize_project_role(role),
            )
        )
        session.commit()

        if allowed:
            result = project_access_service.ensure_project_role_or_403(
                session, project.id, seeded_users[1].id, minimum_role
            )
            assert result.id == project.id
        else:
            with pytest.raises(HTTPException) as error:
                project_access_service.ensure_project_role_or_403(session, project.id, seeded_users[1].id, minimum_role)
            assert error.value.status_code == 403


def test_unknown_role_ranks_as_viewer():
    assert project_access_service.project_role_rank("member") == project_access_service.project_role_rank("viewer")
    assert project_access_service.project_role_rank(None) == project_access_service.project_role_rank("viewer")
    with pytest.raises(ValueError):
        project_access_service.ensure_project_role_or_403(None, 1, 1, "superuser")


@pytest.mark.parametrize("model", [ProjectMember, ProjectInvitation])
def test_role_columns_reject_unknown_values(session_factory, seeded_users, model):
    from app.models import Project

    with session_factory() as session:
        project = Project(name="Constraint Check")
        session.add(project)
        session.flush()
        if model is ProjectMember:
            row = ProjectMember(project_id=project.id, user_id=seeded_users[1].id, role="member")
        else:
            row = ProjectInvitation(project_id=project.id, email="legacy@example.com", role="member")
        session.add(row)
        with pytest.raises(IntegrityError):
            session.commit()
