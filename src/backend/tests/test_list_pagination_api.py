from app.services import activity_logs as activity_log_service
from app.services import notifications as notification_service


def test_projects_list_supports_pagination_and_meta(client, auth_headers):
    created_ids = []
    for index in range(5):
        resp = client.post(
            "/api/v1/projects",
            json={"name": f"Paginated Project {index}"},
            headers=auth_headers,
        )
        assert resp.status_code == 201
        created_ids.append(resp.json()["data"]["id"])

    # Default unpaginated response stays backward-compatible while exposing meta.
    all_resp = client.get("/api/v1/projects", headers=auth_headers)
    assert all_resp.status_code == 200
    all_body = all_resp.json()
    assert len(all_body["data"]) == 5
    assert all_body["meta"] == {
        "total": 5,
        "limit": None,
        "offset": 0,
        "has_more": False,
    }

    page1 = client.get("/api/v1/projects?limit=2&offset=0", headers=auth_headers)
    assert page1.status_code == 200
    p1_body = page1.json()
    assert [p["id"] for p in p1_body["data"]] == created_ids[:2]
    assert p1_body["meta"] == {"total": 5, "limit": 2, "offset": 0, "has_more": True}

    page2 = client.get("/api/v1/projects?limit=2&offset=2", headers=auth_headers)
    assert page2.status_code == 200
    p2_body = page2.json()
    assert [p["id"] for p in p2_body["data"]] == created_ids[2:4]
    assert p2_body["meta"] == {"total": 5, "limit": 2, "offset": 2, "has_more": True}

    page3 = client.get("/api/v1/projects?limit=2&offset=4", headers=auth_headers)
    assert page3.status_code == 200
    p3_body = page3.json()
    assert [p["id"] for p in p3_body["data"]] == created_ids[4:]
    assert p3_body["meta"] == {"total": 5, "limit": 2, "offset": 4, "has_more": False}


def test_documents_and_contracts_list_support_pagination_and_type_filter(client, auth_headers):
    proj_resp = client.post("/api/v1/projects", json={"name": "Contracts Paging"}, headers=auth_headers)
    project_id = proj_resp.json()["data"]["id"]

    for index, doc_type in enumerate(("MSA", "SOW", "MSA", "NDA", "MSA")):
        resp = client.post(
            f"/api/v1/projects/{project_id}/contracts",
            json={"title": f"Contract {index}", "contract_type": doc_type},
            headers=auth_headers,
        )
        assert resp.status_code == 201

    page = client.get(
        f"/api/v1/projects/{project_id}/contracts?contract_type=MSA&limit=2&offset=1",
        headers=auth_headers,
    )
    assert page.status_code == 200
    body = page.json()
    assert len(body["data"]) == 2
    assert all(item["contract_type"] == "MSA" for item in body["data"])
    assert body["meta"] == {"total": 3, "limit": 2, "offset": 1, "has_more": False}

    docs_page = client.get(
        f"/api/v1/projects/{project_id}/documents?document_type=MSA&limit=1&offset=0",
        headers=auth_headers,
    )
    assert docs_page.status_code == 200
    docs_body = docs_page.json()
    assert len(docs_body["data"]) == 1
    assert docs_body["meta"] == {"total": 3, "limit": 1, "offset": 0, "has_more": True}


def test_notifications_and_activity_logs_support_pagination(client, auth_headers, session_factory):
    proj_resp = client.post("/api/v1/projects", json={"name": "Feed Paging"}, headers=auth_headers)
    project_id = proj_resp.json()["data"]["id"]
    me_id = client.get("/api/v1/auth/me", headers=auth_headers).json()["data"]["id"]

    with session_factory() as session:
        for index in range(6):
            notification_service.create_notification(
                session,
                user_id=me_id,
                notification_type="document_uploaded",
                title=f"Notification {index}",
                project_id=project_id,
            )
            activity_log_service.record(
                session,
                project_id=project_id,
                user_id=me_id,
                action="created",
                entity_type="document",
                entity_id=index + 1,
                description=f"Activity {index}",
            )
        session.commit()

    notif_p1 = client.get("/api/v1/notifications?limit=2&offset=0", headers=auth_headers)
    assert notif_p1.status_code == 200
    n1 = notif_p1.json()
    assert len(n1["data"]["items"]) == 2
    assert n1["meta"] == {"total": 6, "limit": 2, "offset": 0, "has_more": True}

    notif_p3 = client.get("/api/v1/notifications?limit=2&offset=4", headers=auth_headers)
    assert notif_p3.status_code == 200
    n3 = notif_p3.json()
    assert len(n3["data"]["items"]) == 2
    assert n3["meta"] == {"total": 6, "limit": 2, "offset": 4, "has_more": False}

    logs_p1 = client.get(f"/api/v1/projects/{project_id}/activity-logs?limit=2&offset=1", headers=auth_headers)
    assert logs_p1.status_code == 200
    l1 = logs_p1.json()
    assert len(l1["data"]) == 2
    assert l1["meta"] == {"total": 6, "limit": 2, "offset": 1, "has_more": True}


def test_requirements_test_cases_and_members_support_pagination_and_status_filter(client, auth_headers):
    proj_resp = client.post("/api/v1/projects", json={"name": "Trace Paging"}, headers=auth_headers)
    project_id = proj_resp.json()["data"]["id"]
    doc_resp = client.post(
        f"/api/v1/projects/{project_id}/documents",
        json={"title": "Policy", "document_type": "POLICY"},
        headers=auth_headers,
    )
    doc_id = doc_resp.json()["data"]["id"]

    for index, status_value in enumerate(("active", "draft", "active", "active")):
        r = client.post(
            f"/api/v1/projects/{project_id}/requirements",
            json={
                "document_id": doc_id,
                "requirement_code": f"REQ-{index + 1:03d}",
                "title": f"Requirement {index + 1}",
                "status": status_value,
            },
            headers=auth_headers,
        )
        assert r.status_code == 201
        tc = client.post(
            f"/api/v1/projects/{project_id}/test-cases",
            json={
                "test_case_code": f"TC-{index + 1:03d}",
                "title": f"Test Case {index + 1}",
                "status": status_value,
            },
            headers=auth_headers,
        )
        assert tc.status_code == 201

    req_page = client.get(
        f"/api/v1/projects/{project_id}/requirements?status=active&limit=2&offset=0",
        headers=auth_headers,
    )
    assert req_page.status_code == 200
    assert len(req_page.json()["data"]) == 2
    assert req_page.json()["meta"] == {"total": 3, "limit": 2, "offset": 0, "has_more": True}

    tc_page = client.get(
        f"/api/v1/projects/{project_id}/test-cases?status=active&limit=2&offset=2",
        headers=auth_headers,
    )
    assert tc_page.status_code == 200
    assert len(tc_page.json()["data"]) == 1
    assert tc_page.json()["meta"] == {"total": 3, "limit": 2, "offset": 2, "has_more": False}

    members_page = client.get(f"/api/v1/projects/{project_id}/members?limit=1&offset=0", headers=auth_headers)
    assert members_page.status_code == 200
    assert members_page.json()["meta"] == {"total": 1, "limit": 1, "offset": 0, "has_more": False}
