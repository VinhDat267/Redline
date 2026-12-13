def test_requirement_crud_flow(client, auth_headers):
    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Requirement Demo", "description": "Requirement parent"},
        headers=auth_headers,
    )
    project_id = project_response.json()["data"]["id"]
    document_response = client.post(
        f"/api/v1/projects/{project_id}/documents",
        json={
            "title": "SRS",
            "document_type": "SRS",
            "description": "Requirement parent doc",
        },
        headers=auth_headers,
    )
    document_id = document_response.json()["data"]["id"]

    create_response = client.post(
        f"/api/v1/projects/{project_id}/requirements",
        json={
            "document_id": document_id,
            "requirement_code": "REQ-RV-02",
            "title": "Review workflow must support comment confirmation",
            "description": "Short requirement description",
            "source_section": "Section 4.2",
        },
        headers=auth_headers,
    )
    assert create_response.status_code == 201
    created_requirement = create_response.json()["data"]
    requirement_id = created_requirement["id"]
    assert created_requirement["requirement_code"] == "REQ-RV-02"

    list_response = client.get(f"/api/v1/projects/{project_id}/requirements", headers=auth_headers)
    assert list_response.status_code == 200
    assert len(list_response.json()["data"]) == 1

    detail_response = client.get(f"/api/v1/requirements/{requirement_id}", headers=auth_headers)
    assert detail_response.status_code == 200
    assert detail_response.json()["data"]["document_id"] == document_id

    update_response = client.patch(
        f"/api/v1/requirements/{requirement_id}",
        json={"title": "Updated requirement title", "status": "approved"},
        headers=auth_headers,
    )
    assert update_response.status_code == 200
    assert update_response.json()["data"]["status"] == "approved"

    delete_response = client.delete(f"/api/v1/requirements/{requirement_id}", headers=auth_headers)
    assert delete_response.status_code == 204

    missing_response = client.get(f"/api/v1/requirements/{requirement_id}", headers=auth_headers)
    assert missing_response.status_code == 404


def test_requirement_routes_require_project_membership(client, auth_headers, register_user):
    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Requirement Access Demo", "description": "Membership enforcement"},
        headers=auth_headers,
    )
    project_id = project_response.json()["data"]["id"]
    document_response = client.post(
        f"/api/v1/projects/{project_id}/documents",
        json={
            "title": "Protected Requirement Doc",
            "document_type": "SRS",
        },
        headers=auth_headers,
    )
    document_id = document_response.json()["data"]["id"]

    create_response = client.post(
        f"/api/v1/projects/{project_id}/requirements",
        json={
            "document_id": document_id,
            "requirement_code": "REQ-LOCKED-01",
            "title": "Protected requirement",
        },
        headers=auth_headers,
    )
    requirement_id = create_response.json()["data"]["id"]

    outsider = register_user(email="req-outsider@example.com", display_name="Req Outsider")

    list_response = client.get(
        f"/api/v1/projects/{project_id}/requirements",
        headers=outsider["headers"],
    )
    assert list_response.status_code == 404

    detail_response = client.get(f"/api/v1/requirements/{requirement_id}", headers=outsider["headers"])
    assert detail_response.status_code == 404


def test_patch_requirement_rejects_null_title_and_preserves_omitted_fields(client, auth_headers):
    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Requirement Partial Patch", "description": "Preserve omitted fields"},
        headers=auth_headers,
    )
    assert project_response.status_code == 201
    project_id = project_response.json()["data"]["id"]

    document_response = client.post(
        f"/api/v1/projects/{project_id}/documents",
        json={"title": "SRS", "document_type": "SRS"},
        headers=auth_headers,
    )
    assert document_response.status_code == 201
    document_id = document_response.json()["data"]["id"]

    create_response = client.post(
        f"/api/v1/projects/{project_id}/requirements",
        json={
            "document_id": document_id,
            "requirement_code": "REQ-PATCH-01",
            "title": "Initial requirement title",
            "description": "Original description",
            "source_section": "Section 1.1",
            "status": "draft",
        },
        headers=auth_headers,
    )
    assert create_response.status_code == 201
    requirement_id = create_response.json()["data"]["id"]

    partial_patch_response = client.patch(
        f"/api/v1/requirements/{requirement_id}",
        json={"status": "approved"},
        headers=auth_headers,
    )
    assert partial_patch_response.status_code == 200
    patched_requirement = partial_patch_response.json()["data"]
    assert patched_requirement["title"] == "Initial requirement title"
    assert patched_requirement["description"] == "Original description"
    assert patched_requirement["source_section"] == "Section 1.1"
    assert patched_requirement["status"] == "approved"

    null_title_response = client.patch(
        f"/api/v1/requirements/{requirement_id}",
        json={"title": None},
        headers=auth_headers,
    )
    assert null_title_response.status_code == 422

    persisted_response = client.get(f"/api/v1/requirements/{requirement_id}", headers=auth_headers)
    assert persisted_response.status_code == 200
    assert persisted_response.json()["data"]["title"] == "Initial requirement title"
    assert persisted_response.json()["data"]["status"] == "approved"


def test_requirement_schemas_enforce_varchar_max_lengths(client, auth_headers):
    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Requirement Length Validation", "description": "Schema bounds"},
        headers=auth_headers,
    )
    assert project_response.status_code == 201
    project_id = project_response.json()["data"]["id"]

    document_response = client.post(
        f"/api/v1/projects/{project_id}/documents",
        json={"title": "SRS", "document_type": "SRS"},
        headers=auth_headers,
    )
    assert document_response.status_code == 201
    document_id = document_response.json()["data"]["id"]

    base_payload = {
        "document_id": document_id,
        "requirement_code": "REQ-BOUND-01",
        "title": "Valid requirement title",
    }
    for overrides in (
        {"requirement_code": "r" * 101},
        {"title": "t" * 256},
        {"source_section": "s" * 256},
        {"source_block_key": "b" * 256},
        {"status": "u" * 101},
    ):
        response = client.post(
            f"/api/v1/projects/{project_id}/requirements",
            json={**base_payload, **overrides},
            headers=auth_headers,
        )
        assert response.status_code == 422

    create_response = client.post(
        f"/api/v1/projects/{project_id}/requirements",
        json={
            "document_id": document_id,
            "requirement_code": "r" * 100,
            "title": "t" * 255,
            "description": "d" * 1200,
            "source_section": "s" * 255,
            "source_block_key": "b" * 255,
            "status": "u" * 100,
        },
        headers=auth_headers,
    )
    assert create_response.status_code == 201
    requirement_id = create_response.json()["data"]["id"]

    for payload in (
        {"title": "t" * 256},
        {"source_section": "s" * 256},
        {"source_block_key": "b" * 256},
        {"status": "u" * 101},
        {"title": None},
    ):
        patch_response = client.patch(
            f"/api/v1/requirements/{requirement_id}",
            json=payload,
            headers=auth_headers,
        )
        assert patch_response.status_code == 422
