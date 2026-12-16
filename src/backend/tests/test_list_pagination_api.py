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


def test_secondary_list_endpoints_support_limit_offset_and_meta(
    client,
    auth_headers,
    register_user,
    session_factory,
):
    from io import BytesIO
    from docx import Document as DocxDocument
    from app.models import User

    def make_docx(lines: list[str]) -> bytes:
        doc = DocxDocument()
        doc.add_paragraph("1. Scope", style="Heading 1")
        for line in lines:
            doc.add_paragraph(line)
        buf = BytesIO()
        doc.save(buf)
        return buf.getvalue()

    proj = client.post("/api/v1/projects", json={"name": "Secondary Paging"}, headers=auth_headers).json()["data"]
    project_id = proj["id"]

    # Verified invitee sees paginated /auth/my-invitations.
    invitee = register_user(email="myinv-pager@example.com", display_name="Invitee Pager")
    with session_factory() as session:
        u = session.get(User, invitee["user"]["id"])
        u.email_verified = True
        session.add(u)
        session.commit()
    client.post(
        f"/api/v1/projects/{project_id}/members",
        json={"user_email": "myinv-pager@example.com", "role": "viewer"},
        headers=auth_headers,
    )
    my_inv = client.get("/api/v1/auth/my-invitations?limit=1&offset=0", headers=invitee["headers"])
    assert my_inv.status_code == 200
    assert my_inv.json()["meta"] == {"total": 1, "limit": 1, "offset": 0, "has_more": False}

    # Contract + drafts + compare run + clause changes + chat sessions/messages + mappings + batch items.
    contract = client.post(
        f"/api/v1/projects/{project_id}/contracts",
        json={"title": "Master Agreement", "contract_type": "MSA"},
        headers=auth_headers,
    ).json()["data"]
    contract_id = contract["id"]
    d1 = client.post(
        f"/api/v1/contracts/{contract_id}/drafts",
        data={"draft_label": "v1"},
        files={"file": ("v1.docx", make_docx(["Clause A.", "Clause B."]), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        headers=auth_headers,
    ).json()["data"]
    d2 = client.post(
        f"/api/v1/contracts/{contract_id}/drafts",
        data={"draft_label": "v2"},
        files={"file": ("v2.docx", make_docx(["Clause A revised.", "Clause B revised.", "Clause C added."]), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        headers=auth_headers,
    ).json()["data"]
    assert client.post(f"/api/v1/contract-drafts/{d1['id']}/parse", headers=auth_headers).status_code == 200
    assert client.post(f"/api/v1/contract-drafts/{d2['id']}/parse", headers=auth_headers).status_code == 200

    cr1 = client.post(
        f"/api/v1/contracts/{contract_id}/compare-runs",
        json={"source_draft_id": d1["id"], "target_draft_id": d2["id"]},
        headers=auth_headers,
    ).json()["data"]
    compare_runs_page = client.get(
        f"/api/v1/contracts/{contract_id}/compare-runs?limit=1&offset=0",
        headers=auth_headers,
    )
    assert compare_runs_page.status_code == 200
    assert compare_runs_page.json()["meta"] == {"total": 1, "limit": 1, "offset": 0, "has_more": False}

    clause_page = client.get(
        f"/api/v1/contract-compare-runs/{cr1['id']}/clause-changes?limit=2&offset=0",
        headers=auth_headers,
    )
    assert clause_page.status_code == 200
    assert len(clause_page.json()["data"]) == 2
    assert clause_page.json()["meta"]["total"] >= 3
    assert clause_page.json()["meta"]["has_more"] is True

    chat_session = client.post(
        f"/api/v1/contracts/{contract_id}/chat/sessions",
        json={"draft_id": d2["id"], "title": "Session 1"},
        headers=auth_headers,
    ).json()["data"]
    sessions_page = client.get(
        f"/api/v1/contracts/{contract_id}/chat/sessions?limit=1&offset=0",
        headers=auth_headers,
    )
    assert sessions_page.status_code == 200
    assert sessions_page.json()["meta"] == {"total": 1, "limit": 1, "offset": 0, "has_more": False}

    msgs_page = client.get(
        f"/api/v1/contracts/{contract_id}/chat/sessions/{chat_session['id']}/messages?limit=10&offset=0",
        headers=auth_headers,
    )
    assert msgs_page.status_code == 200
    assert msgs_page.json()["meta"] == {"total": 0, "limit": 10, "offset": 0, "has_more": False}

    req = client.post(
        f"/api/v1/projects/{project_id}/requirements",
        json={"document_id": contract_id, "requirement_code": "REQ-MAP-1", "title": "Obligation"},
        headers=auth_headers,
    ).json()["data"]
    for idx in range(2):
        tc = client.post(
            f"/api/v1/projects/{project_id}/test-cases",
            json={"test_case_code": f"TC-MAP-{idx + 1}", "title": f"Check {idx + 1}"},
            headers=auth_headers,
        ).json()["data"]
        client.post(
            f"/api/v1/requirements/{req['id']}/test-case-mappings",
            json={"test_case_id": tc["id"]},
            headers=auth_headers,
        )
    mappings_page = client.get(
        f"/api/v1/requirements/{req['id']}/test-case-mappings?limit=1&offset=0",
        headers=auth_headers,
    )
    assert mappings_page.status_code == 200
    assert len(mappings_page.json()["data"]) == 1
    assert mappings_page.json()["meta"] == {"total": 2, "limit": 1, "offset": 0, "has_more": True}

    cand_page = client.get(
        f"/api/v1/document-versions/{d2['id']}/requirement-candidates?limit=5&offset=0",
        headers=auth_headers,
    )
    assert cand_page.status_code == 200
    assert cand_page.json()["meta"] == {"total": 0, "limit": 5, "offset": 0, "has_more": False}

    batch_job = client.post(
        f"/api/v1/compare-runs/{cr1['id']}/ai-review-drafts/generate",
        json={"force_regenerate": False},
        headers=auth_headers,
    ).json()["data"]
    batch_items_page = client.get(
        f"/api/v1/ai-batch-jobs/{batch_job['job_id']}/items?limit=1&offset=0",
        headers=auth_headers,
    )
    assert batch_items_page.status_code == 200
    assert len(batch_items_page.json()["data"]) == 1
    assert batch_items_page.json()["meta"]["total"] >= 3
    assert batch_items_page.json()["meta"]["has_more"] is True

