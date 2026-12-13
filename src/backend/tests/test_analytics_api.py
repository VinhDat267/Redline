"""Tests for the project analytics endpoint."""

from io import BytesIO

from docx import Document as DocxDocument

from app.models import AIReviewDraft, ChangeItem, CompareRun, DocumentVersion


def _build_docx(body_paragraphs):
    document = DocxDocument()
    for text, style in body_paragraphs:
        paragraph = document.add_paragraph(text)
        if style is not None:
            paragraph.style = style
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _setup_project_with_compare(client, auth_headers):
    """Create a project, document, upload 2 versions, parse, and compare."""
    project_resp = client.post(
        "/api/v1/projects",
        json={"name": "Analytics Project", "description": "Test analytics"},
        headers=auth_headers,
    )
    assert project_resp.status_code == 201
    project_id = project_resp.json()["data"]["id"]

    doc_resp = client.post(
        f"/api/v1/projects/{project_id}/documents",
        json={"title": "Analytics Spec", "document_type": "SRS"},
        headers=auth_headers,
    )
    assert doc_resp.status_code == 201
    document_id = doc_resp.json()["data"]["id"]

    source = _build_docx([
        ("Requirements", "Heading 1"),
        ("The system shall support login.", None),
        ("The system shall write audit logs.", None),
    ])
    target = _build_docx([
        ("Requirements", "Heading 1"),
        ("The system shall support MFA login.", None),
        ("The system shall write audit logs.", None),
        ("The system shall enforce session timeout.", None),
    ])

    for label, payload in [("v1.0", source), ("v2.0", target)]:
        resp = client.post(
            f"/api/v1/documents/{document_id}/versions",
            files={"file": (f"{label}.docx", payload, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
            data={"version_label": label},
            headers=auth_headers,
        )
        assert resp.status_code == 201
        version_id = resp.json()["data"]["id"]
        parse_resp = client.post(f"/api/v1/document-versions/{version_id}/parse", headers=auth_headers)
        assert parse_resp.status_code == 200

    versions_resp = client.get(f"/api/v1/documents/{document_id}/versions", headers=auth_headers)
    versions = versions_resp.json()["data"]
    source_id = next(v["id"] for v in versions if v["version_label"] == "v1.0")
    target_id = next(v["id"] for v in versions if v["version_label"] == "v2.0")

    compare_resp = client.post(
        f"/api/v1/documents/{document_id}/compare-runs",
        json={"source_version_id": source_id, "target_version_id": target_id},
        headers=auth_headers,
    )
    assert compare_resp.status_code == 201

    return project_id


def test_analytics_returns_change_type_and_review_counts(client, auth_headers):
    project_id = _setup_project_with_compare(client, auth_headers)

    resp = client.get(f"/api/v1/projects/{project_id}/analytics", headers=auth_headers)
    assert resp.status_code == 200

    data = resp.json()["data"]

    assert data["total_changes"] > 0
    assert data["total_compare_runs"] == 1
    assert isinstance(data["change_types"], dict)
    assert "added" in data["change_types"]
    assert "removed" in data["change_types"]
    assert "modified" in data["change_types"]
    assert isinstance(data["review_status"], dict)
    assert "open" in data["review_status"]
    assert "resolved" in data["review_status"]
    assert isinstance(data["per_document"], list)
    assert len(data["per_document"]) == 1
    assert data["per_document"][0]["title"] == "Analytics Spec"


def test_analytics_returns_empty_for_project_without_compares(client, auth_headers):
    project_resp = client.post(
        "/api/v1/projects",
        json={"name": "Empty Project", "description": "No documents"},
        headers=auth_headers,
    )
    assert project_resp.status_code == 201
    project_id = project_resp.json()["data"]["id"]

    resp = client.get(f"/api/v1/projects/{project_id}/analytics", headers=auth_headers)
    assert resp.status_code == 200

    data = resp.json()["data"]
    assert data["total_changes"] == 0
    assert data["total_compare_runs"] == 0
    assert data["ai_accuracy_pct"] is None
    assert data["ai_avg_confidence"] is None


def test_analytics_requires_authentication(client, auth_headers):
    project_resp = client.post(
        "/api/v1/projects",
        json={"name": "Auth Test", "description": "Test"},
        headers=auth_headers,
    )
    project_id = project_resp.json()["data"]["id"]

    resp = client.get(f"/api/v1/projects/{project_id}/analytics")
    assert resp.status_code == 401


def _create_project(client, auth_headers, name: str = "Analytics Regression Project") -> int:
    resp = client.post(
        "/api/v1/projects",
        json={"name": name, "description": "Analytics regression test"},
        headers=auth_headers,
    )
    assert resp.status_code == 201
    return resp.json()["data"]["id"]


def _add_compared_document(
    client,
    auth_headers,
    project_id: int,
    *,
    title: str = "Spec Doc",
    source_paragraphs: list[tuple[str, str | None]] | None = None,
    target_paragraphs: list[tuple[str, str | None]] | None = None,
    run_compare: bool = True,
) -> dict:
    doc_resp = client.post(
        f"/api/v1/projects/{project_id}/documents",
        json={"title": title, "document_type": "SRS"},
        headers=auth_headers,
    )
    assert doc_resp.status_code == 201
    document_id = doc_resp.json()["data"]["id"]

    src_body = source_paragraphs or [
        ("Requirements", "Heading 1"),
        ("The system shall support login.", None),
        ("The system shall write audit logs.", None),
    ]
    tgt_body = target_paragraphs or [
        ("Requirements", "Heading 1"),
        ("The system shall support MFA login.", None),
        ("The system shall write audit logs.", None),
        ("The system shall enforce session timeout.", None),
    ]

    version_ids: dict[str, int] = {}
    for label, body in [("v1.0", src_body), ("v2.0", tgt_body)]:
        payload = _build_docx(body)
        upload_resp = client.post(
            f"/api/v1/documents/{document_id}/versions",
            files={
                "file": (
                    f"{label}.docx",
                    payload,
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
            data={"version_label": label},
            headers=auth_headers,
        )
        assert upload_resp.status_code == 201
        version_id = upload_resp.json()["data"]["id"]
        parse_resp = client.post(f"/api/v1/document-versions/{version_id}/parse", headers=auth_headers)
        assert parse_resp.status_code == 200
        version_ids[label] = version_id

    compare_run_id = None
    change_items: list[dict] = []
    if run_compare:
        compare_resp = client.post(
            f"/api/v1/documents/{document_id}/compare-runs",
            json={
                "source_version_id": version_ids["v1.0"],
                "target_version_id": version_ids["v2.0"],
            },
            headers=auth_headers,
        )
        assert compare_resp.status_code == 201
        compare_run_id = compare_resp.json()["data"]["id"]
        items_resp = client.get(f"/api/v1/compare-runs/{compare_run_id}/change-items", headers=auth_headers)
        assert items_resp.status_code == 200
        change_items = items_resp.json()["data"]

    return {
        "document_id": document_id,
        "source_version_id": version_ids["v1.0"],
        "target_version_id": version_ids["v2.0"],
        "compare_run_id": compare_run_id,
        "change_items": change_items,
    }


def test_analytics_excludes_superseded_compare_runs(client, auth_headers):
    project_id = _create_project(client, auth_headers, "Superseded Analytics")
    setup = _add_compared_document(client, auth_headers, project_id, title="Superseded Spec")

    # Resolve a change item on the first run before superseding it.
    first_item_id = setup["change_items"][0]["id"]
    patch_resp = client.patch(
        f"/api/v1/change-items/{first_item_id}",
        json={"review_status": "resolved"},
        headers=auth_headers,
    )
    assert patch_resp.status_code == 200

    # Re-run compare on the exact same (v1, v2) pair to supersede the first run.
    second_compare = client.post(
        f"/api/v1/documents/{setup['document_id']}/compare-runs",
        json={
            "source_version_id": setup["source_version_id"],
            "target_version_id": setup["target_version_id"],
        },
        headers=auth_headers,
    )
    assert second_compare.status_code == 201

    resp = client.get(f"/api/v1/projects/{project_id}/analytics", headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()["data"]

    assert data["total_compare_runs"] == 1
    assert data["compare_runs"] == {"completed": 1}
    assert data["total_changes"] == len(setup["change_items"])
    assert data["change_types"] == {"added": 1, "removed": 0, "modified": 1}
    assert data["review_status"] == {"open": 2, "in_review": 0, "resolved": 0}
    assert data["per_document"] == [
        {
            "document_id": setup["document_id"],
            "title": "Superseded Spec",
            "compare_runs": 1,
            "total_changes": 2,
            "resolved": 0,
        }
    ]


def test_analytics_excludes_stale_compare_runs_after_reparse(client, auth_headers, session_factory):
    project_id = _create_project(client, auth_headers, "Stale Analytics")
    doc_reparsed = _add_compared_document(client, auth_headers, project_id, title="Reparsed Target Spec")
    doc_failed_parse = _add_compared_document(client, auth_headers, project_id, title="Failed Reparse Spec")

    # Re-parse target version of first document -> active_parse_run_id changes, making prior compare stale.
    reparse_resp = client.post(
        f"/api/v1/document-versions/{doc_reparsed['target_version_id']}/parse",
        headers=auth_headers,
    )
    assert reparse_resp.status_code == 200

    # Simulate failed re-parse on source version of second document (parse_status="failed" keeps active_parse_run_id).
    with session_factory() as session:
        src_version = session.get(DocumentVersion, doc_failed_parse["source_version_id"])
        assert src_version is not None
        src_version.parse_status = "failed"
        session.add(src_version)
        session.commit()

    resp = client.get(f"/api/v1/projects/{project_id}/analytics", headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()["data"]

    assert data["total_compare_runs"] == 0
    assert data["compare_runs"] == {}
    assert data["total_changes"] == 0
    assert data["change_types"] == {"added": 0, "removed": 0, "modified": 0}
    assert data["review_status"] == {"open": 0, "in_review": 0, "resolved": 0}
    assert data["ai_accuracy_pct"] is None
    assert data["ai_avg_confidence"] is None
    per_doc_by_id = {row["document_id"]: row for row in data["per_document"]}
    assert per_doc_by_id == {
        doc_reparsed["document_id"]: {
            "document_id": doc_reparsed["document_id"],
            "title": "Reparsed Target Spec",
            "compare_runs": 0,
            "total_changes": 0,
            "resolved": 0,
        },
        doc_failed_parse["document_id"]: {
            "document_id": doc_failed_parse["document_id"],
            "title": "Failed Reparse Spec",
            "compare_runs": 0,
            "total_changes": 0,
            "resolved": 0,
        },
    }


def test_analytics_excludes_failed_and_running_compare_runs(client, auth_headers, session_factory):
    project_id = _create_project(client, auth_headers, "Failed Running Analytics")
    doc_active = _add_compared_document(client, auth_headers, project_id, title="Active Doc")
    doc_only_failed = _add_compared_document(
        client,
        auth_headers,
        project_id,
        title="Only Failed Doc",
        run_compare=False,
    )

    with session_factory() as session:
        active_src = session.get(DocumentVersion, doc_active["source_version_id"])
        active_tgt = session.get(DocumentVersion, doc_active["target_version_id"])
        assert active_src is not None and active_tgt is not None

        for idx, status_name in enumerate(["failed", "running"]):
            non_completed_run = CompareRun(
                source_version_id=active_src.id,
                target_version_id=active_tgt.id,
                source_parse_run_id=active_src.active_parse_run_id,
                target_parse_run_id=active_tgt.active_parse_run_id,
                compare_status=status_name,
            )
            session.add(non_completed_run)
            session.flush()
            session.add(
                ChangeItem(
                    compare_run_id=non_completed_run.id,
                    source_version_id=active_src.id,
                    target_version_id=active_tgt.id,
                    change_type="removed",
                    surface_type="body",
                    surface_key=f"non-completed-{idx}",
                    review_status="resolved",
                )
            )

        failed_src = session.get(DocumentVersion, doc_only_failed["source_version_id"])
        failed_tgt = session.get(DocumentVersion, doc_only_failed["target_version_id"])
        assert failed_src is not None and failed_tgt is not None
        only_failed_run = CompareRun(
            source_version_id=failed_src.id,
            target_version_id=failed_tgt.id,
            source_parse_run_id=failed_src.active_parse_run_id,
            target_parse_run_id=failed_tgt.active_parse_run_id,
            compare_status="failed",
        )
        session.add(only_failed_run)
        session.flush()
        session.add(
            ChangeItem(
                compare_run_id=only_failed_run.id,
                source_version_id=failed_src.id,
                target_version_id=failed_tgt.id,
                change_type="added",
                surface_type="body",
                surface_key="failed-doc-item",
                review_status="open",
            )
        )
        session.commit()

    resp = client.get(f"/api/v1/projects/{project_id}/analytics", headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()["data"]

    assert data["total_compare_runs"] == 1
    assert data["compare_runs"] == {"completed": 1}
    assert data["total_changes"] == 2
    assert data["change_types"] == {"added": 1, "removed": 0, "modified": 1}
    assert data["review_status"] == {"open": 2, "in_review": 0, "resolved": 0}
    per_doc_by_id = {row["document_id"]: row for row in data["per_document"]}
    assert per_doc_by_id == {
        doc_active["document_id"]: {
            "document_id": doc_active["document_id"],
            "title": "Active Doc",
            "compare_runs": 1,
            "total_changes": 2,
            "resolved": 0,
        },
        doc_only_failed["document_id"]: {
            "document_id": doc_only_failed["document_id"],
            "title": "Only Failed Doc",
            "compare_runs": 0,
            "total_changes": 0,
            "resolved": 0,
        },
    }


def test_analytics_accumulates_risk_levels_and_excludes_non_generated_drafts(client, auth_headers, session_factory):
    project_id = _create_project(client, auth_headers, "Risk Accumulation Analytics")
    setup = _add_compared_document(
        client,
        auth_headers,
        project_id,
        title="Risk Spec",
        source_paragraphs=[
            ("Req 1 old", None),
            ("Req 2 old", None),
            ("Req 3 old", None),
            ("Req 4 old", None),
            ("Req 5 old", None),
        ],
        target_paragraphs=[
            ("Req 1 new", None),
            ("Req 2 new", None),
            ("Req 3 new", None),
            ("Req 4 new", None),
            ("Req 5 new", None),
        ],
    )
    items = setup["change_items"]
    assert len(items) == 5

    with session_factory() as session:
        drafts = [
            AIReviewDraft(
                change_item_id=items[0]["id"],
                explanation="High risk uppercase",
                risk_level="HIGH",
                generation_status="generated",
                confidence=0.9,
            ),
            AIReviewDraft(
                change_item_id=items[1]["id"],
                explanation="High risk lowercase",
                risk_level="high",
                generation_status="generated",
                confidence=0.8,
            ),
            AIReviewDraft(
                change_item_id=items[2]["id"],
                explanation="Medium risk mixed case",
                risk_level="Medium",
                generation_status="generated",
                confidence=0.7,
            ),
            AIReviewDraft(
                change_item_id=items[3]["id"],
                explanation="Failed draft should be excluded",
                risk_level="low",
                generation_status="failed",
                confidence=0.5,
            ),
            AIReviewDraft(
                change_item_id=items[4]["id"],
                explanation="Pending draft should be excluded",
                risk_level="medium",
                generation_status="pending",
                confidence=0.4,
            ),
        ]
        session.add_all(drafts)
        session.commit()

    resp = client.get(f"/api/v1/projects/{project_id}/analytics", headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()["data"]

    assert data["ai_generation"] == {"pending": 1, "generated": 3, "failed": 1}
    assert data["risk_levels"] == {"low": 0, "medium": 1, "high": 2}


def test_analytics_ai_accuracy_handles_resolved_and_in_review_items(client, auth_headers, session_factory):
    project_id = _create_project(client, auth_headers, "AI Accuracy Analytics")
    setup = _add_compared_document(
        client,
        auth_headers,
        project_id,
        title="Accuracy Spec",
        source_paragraphs=[
            ("Baseline requirement.", None),
        ],
        target_paragraphs=[
            ("Baseline requirement.", None),
            ("The system shall validate clause 1.", None),
            ("The system shall validate clause 2.", None),
            ("The system shall validate clause 3.", None),
            ("The system shall validate clause 4.", None),
            ("The system shall validate clause 5.", None),
            ("The system shall validate clause 6.", None),
        ],
    )
    items = setup["change_items"]
    assert len(items) == 6

    with session_factory() as session:
        # 1. Resolved + AI recommended "in_review" -> accurate
        session.get(ChangeItem, items[0]["id"]).review_status = "resolved"
        # 2. Resolved + AI recommended "IN_REVIEW" (case-insensitive) -> accurate
        session.get(ChangeItem, items[1]["id"]).review_status = "resolved"
        # 3. In review + AI recommended "in_review" -> accurate
        session.get(ChangeItem, items[2]["id"]).review_status = "in_review"
        # 4. Resolved + AI recommended "open" -> inaccurate
        session.get(ChangeItem, items[3]["id"]).review_status = "resolved"
        # 5. Open + AI recommended "open" -> excluded (not yet reviewed)
        session.get(ChangeItem, items[4]["id"]).review_status = "open"
        # 6. Resolved + failed draft recommending "in_review" -> excluded (not generated)
        session.get(ChangeItem, items[5]["id"]).review_status = "resolved"

        session.add_all([
            AIReviewDraft(
                change_item_id=items[0]["id"],
                explanation="Draft 1",
                recommended_review_status="in_review",
                generation_status="generated",
                confidence=0.8,
            ),
            AIReviewDraft(
                change_item_id=items[1]["id"],
                explanation="Draft 2",
                recommended_review_status="IN_REVIEW",
                generation_status="generated",
                confidence=0.8,
            ),
            AIReviewDraft(
                change_item_id=items[2]["id"],
                explanation="Draft 3",
                recommended_review_status="in_review",
                generation_status="generated",
                confidence=0.8,
            ),
            AIReviewDraft(
                change_item_id=items[3]["id"],
                explanation="Draft 4",
                recommended_review_status="open",
                generation_status="generated",
                confidence=0.8,
            ),
            AIReviewDraft(
                change_item_id=items[4]["id"],
                explanation="Draft 5",
                recommended_review_status="open",
                generation_status="generated",
                confidence=0.8,
            ),
            AIReviewDraft(
                change_item_id=items[5]["id"],
                explanation="Draft 6",
                recommended_review_status="in_review",
                generation_status="failed",
                confidence=0.8,
            ),
        ])
        session.commit()

    resp = client.get(f"/api/v1/projects/{project_id}/analytics", headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()["data"]

    # 3 accurate out of 4 reviewed generated items -> 75.0%
    assert data["ai_accuracy_pct"] == 75.0


def test_analytics_returns_zero_avg_confidence_instead_of_none(client, auth_headers, session_factory):
    project_id = _create_project(client, auth_headers, "Zero Confidence Analytics")
    setup = _add_compared_document(client, auth_headers, project_id, title="Confidence Spec")
    items = setup["change_items"]
    assert len(items) == 2

    with session_factory() as session:
        session.add_all([
            AIReviewDraft(
                change_item_id=items[0]["id"],
                explanation="Zero confidence generated draft",
                generation_status="generated",
                confidence=0.0,
            ),
            AIReviewDraft(
                change_item_id=items[1]["id"],
                explanation="Failed draft should not affect avg confidence",
                generation_status="failed",
                confidence=0.9,
            ),
        ])
        session.commit()

    resp = client.get(f"/api/v1/projects/{project_id}/analytics", headers=auth_headers)
    assert resp.status_code == 200
    data = resp.json()["data"]

    assert data["ai_avg_confidence"] == 0.0
    assert data["ai_avg_confidence"] is not None
