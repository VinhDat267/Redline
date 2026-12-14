def test_test_case_crud_flow(client, auth_headers):
    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Test Case Demo", "description": "Test case parent"},
        headers=auth_headers,
    )
    project_id = project_response.json()["data"]["id"]

    create_response = client.post(
        f"/api/v1/projects/{project_id}/test-cases",
        json={
            "test_case_code": "TC-RV-05",
            "title": "Confirm review comment persistence",
            "description": "Short test case description",
            "priority": "high",
            "status": "ready",
        },
        headers=auth_headers,
    )
    assert create_response.status_code == 201
    created_test_case = create_response.json()["data"]
    test_case_id = created_test_case["id"]
    assert created_test_case["test_case_code"] == "TC-RV-05"

    list_response = client.get(f"/api/v1/projects/{project_id}/test-cases", headers=auth_headers)
    assert list_response.status_code == 200
    assert len(list_response.json()["data"]) == 1

    detail_response = client.get(f"/api/v1/test-cases/{test_case_id}", headers=auth_headers)
    assert detail_response.status_code == 200
    assert detail_response.json()["data"]["priority"] == "high"

    update_response = client.patch(
        f"/api/v1/test-cases/{test_case_id}",
        json={"status": "implemented", "title": "Updated test title"},
        headers=auth_headers,
    )
    assert update_response.status_code == 200
    assert update_response.json()["data"]["status"] == "implemented"

    delete_response = client.delete(f"/api/v1/test-cases/{test_case_id}", headers=auth_headers)
    assert delete_response.status_code == 204

    missing_response = client.get(f"/api/v1/test-cases/{test_case_id}", headers=auth_headers)
    assert missing_response.status_code == 404


def test_test_case_routes_require_project_membership(client, auth_headers, register_user):
    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Test Case Access Demo", "description": "Membership enforcement"},
        headers=auth_headers,
    )
    project_id = project_response.json()["data"]["id"]

    create_response = client.post(
        f"/api/v1/projects/{project_id}/test-cases",
        json={
            "test_case_code": "TC-LOCKED-01",
            "title": "Protected test case",
        },
        headers=auth_headers,
    )
    test_case_id = create_response.json()["data"]["id"]

    outsider = register_user(email="tc-outsider@example.com", display_name="TC Outsider")

    list_response = client.get(
        f"/api/v1/projects/{project_id}/test-cases",
        headers=outsider["headers"],
    )
    assert list_response.status_code == 404

    detail_response = client.get(f"/api/v1/test-cases/{test_case_id}", headers=outsider["headers"])
    assert detail_response.status_code == 404


def test_patch_test_case_rejects_null_title_and_preserves_omitted_fields(client, auth_headers):
    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Test Case Partial Patch", "description": "Preserve omitted fields"},
        headers=auth_headers,
    )
    assert project_response.status_code == 201
    project_id = project_response.json()["data"]["id"]

    create_response = client.post(
        f"/api/v1/projects/{project_id}/test-cases",
        json={
            "test_case_code": "TC-PATCH-01",
            "title": "Initial test case title",
            "description": "Original test case description",
            "priority": "high",
            "status": "ready",
        },
        headers=auth_headers,
    )
    assert create_response.status_code == 201
    test_case_id = create_response.json()["data"]["id"]

    partial_patch_response = client.patch(
        f"/api/v1/test-cases/{test_case_id}",
        json={"status": "implemented"},
        headers=auth_headers,
    )
    assert partial_patch_response.status_code == 200
    patched_test_case = partial_patch_response.json()["data"]
    assert patched_test_case["title"] == "Initial test case title"
    assert patched_test_case["description"] == "Original test case description"
    assert patched_test_case["priority"] == "high"
    assert patched_test_case["status"] == "implemented"

    null_title_response = client.patch(
        f"/api/v1/test-cases/{test_case_id}",
        json={"title": None},
        headers=auth_headers,
    )
    assert null_title_response.status_code == 422

    persisted_response = client.get(f"/api/v1/test-cases/{test_case_id}", headers=auth_headers)
    assert persisted_response.status_code == 200
    assert persisted_response.json()["data"]["title"] == "Initial test case title"
    assert persisted_response.json()["data"]["status"] == "implemented"


def test_test_case_schemas_enforce_varchar_max_lengths(client, auth_headers):
    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Test Case Length Validation", "description": "Schema bounds"},
        headers=auth_headers,
    )
    assert project_response.status_code == 201
    project_id = project_response.json()["data"]["id"]

    base_payload = {
        "test_case_code": "TC-BOUND-01",
        "title": "Valid test case title",
    }
    for overrides in (
        {"test_case_code": "c" * 101},
        {"title": "t" * 256},
        {"priority": "p" * 101},
        {"status": "s" * 101},
    ):
        response = client.post(
            f"/api/v1/projects/{project_id}/test-cases",
            json={**base_payload, **overrides},
            headers=auth_headers,
        )
        assert response.status_code == 422

    create_response = client.post(
        f"/api/v1/projects/{project_id}/test-cases",
        json={
            "test_case_code": "c" * 100,
            "title": "t" * 255,
            "description": "d" * 1200,
            "priority": "p" * 100,
            "status": "s" * 100,
        },
        headers=auth_headers,
    )
    assert create_response.status_code == 201
    test_case_id = create_response.json()["data"]["id"]

    for payload in (
        {"title": "t" * 256},
        {"priority": "p" * 101},
        {"status": "s" * 101},
        {"title": None},
    ):
        patch_response = client.patch(
            f"/api/v1/test-cases/{test_case_id}",
            json=payload,
            headers=auth_headers,
        )
        assert patch_response.status_code == 422


def test_duplicate_test_case_code_returns_409_and_preserves_existing(client, auth_headers):
    project1_id = client.post(
        "/api/v1/projects",
        json={"name": "Test Case Duplicate Project 1"},
        headers=auth_headers,
    ).json()["data"]["id"]
    project2_id = client.post(
        "/api/v1/projects",
        json={"name": "Test Case Duplicate Project 2"},
        headers=auth_headers,
    ).json()["data"]["id"]

    first_response = client.post(
        f"/api/v1/projects/{project1_id}/test-cases",
        json={"test_case_code": "TC-DUP-01", "title": "Original check"},
        headers=auth_headers,
    )
    assert first_response.status_code == 201
    first_id = first_response.json()["data"]["id"]

    duplicate_response = client.post(
        f"/api/v1/projects/{project1_id}/test-cases",
        json={"test_case_code": "TC-DUP-01", "title": "Duplicate check"},
        headers=auth_headers,
    )
    assert duplicate_response.status_code == 409
    assert duplicate_response.json()["detail"] == "Test case code already exists"

    existing = client.get(f"/api/v1/test-cases/{first_id}", headers=auth_headers)
    assert existing.status_code == 200
    assert existing.json()["data"]["title"] == "Original check"

    other_project_response = client.post(
        f"/api/v1/projects/{project2_id}/test-cases",
        json={"test_case_code": "TC-DUP-01", "title": "Same code in another project"},
        headers=auth_headers,
    )
    assert other_project_response.status_code == 201


def test_update_test_case_maps_duplicate_code_integrity_error_to_409_and_reraises_other(
    client,
    auth_headers,
    session_factory,
    monkeypatch,
):
    import pytest
    from fastapi import HTTPException
    from sqlalchemy.exc import IntegrityError

    from app.models import TestCase
    from app.schemas.test_case import TestCaseCreate, TestCaseUpdate
    from app.services import test_cases as test_case_service

    project_id = client.post(
        "/api/v1/projects",
        json={"name": "Test Case Integrity Service Test"},
        headers=auth_headers,
    ).json()["data"]["id"]

    tc1_id = client.post(
        f"/api/v1/projects/{project_id}/test-cases",
        json={"test_case_code": "TC-UPD-01", "title": "First check"},
        headers=auth_headers,
    ).json()["data"]["id"]
    tc2_id = client.post(
        f"/api/v1/projects/{project_id}/test-cases",
        json={"test_case_code": "TC-UPD-02", "title": "Second check"},
        headers=auth_headers,
    ).json()["data"]["id"]
    assert tc1_id != tc2_id

    with session_factory() as session:
        tc2 = session.get(TestCase, tc2_id)
        assert tc2 is not None
        tc2.test_case_code = "TC-UPD-01"
        with pytest.raises(HTTPException) as exc_info:
            test_case_service.update_test_case(session, tc2, TestCaseUpdate(title="Changed check"))
        assert exc_info.value.status_code == 409
        assert exc_info.value.detail == "Test case code already exists"

    with session_factory() as session:
        persisted_tc2 = session.get(TestCase, tc2_id)
        assert persisted_tc2 is not None
        assert persisted_tc2.test_case_code == "TC-UPD-02"
        assert persisted_tc2.title == "Second check"

    with session_factory() as session:
        def _raise_other_integrity_error():
            raise IntegrityError(
                "INSERT INTO test_cases",
                {},
                Exception("NOT NULL constraint failed: test_cases.title"),
            )

        monkeypatch.setattr(session, "commit", _raise_other_integrity_error)
        with pytest.raises(IntegrityError):
            test_case_service.create_test_case(
                session,
                project_id,
                TestCaseCreate(test_case_code="TC-OTHER-01", title="Other error"),
            )
