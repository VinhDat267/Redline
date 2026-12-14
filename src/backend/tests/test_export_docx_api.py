"""Tests for the DOCX export endpoint."""

from io import BytesIO

from docx import Document as DocxDocument


def _build_compare_docx(*, body_paragraphs: list[tuple[str, str | None]]) -> bytes:
    document = DocxDocument()
    for text, style in body_paragraphs:
        paragraph = document.add_paragraph(text)
        if style is not None:
            paragraph.style = style
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _create_project_and_document(client, auth_headers, *, project_name, document_title):
    project_response = client.post(
        "/api/v1/projects",
        json={"name": project_name, "description": "Export test project"},
        headers=auth_headers,
    )
    assert project_response.status_code == 201
    project_id = project_response.json()["data"]["id"]

    document_response = client.post(
        f"/api/v1/projects/{project_id}/documents",
        json={"title": document_title, "document_type": "SRS", "description": "Test"},
        headers=auth_headers,
    )
    assert document_response.status_code == 201
    return document_response.json()["data"]["id"]


def _upload_and_parse(client, auth_headers, *, document_id, version_label, payload):
    response = client.post(
        f"/api/v1/documents/{document_id}/versions",
        files={
            "file": (
                f"{version_label}.docx",
                payload,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        data={"version_label": version_label},
        headers=auth_headers,
    )
    assert response.status_code == 201
    version_id = response.json()["data"]["id"]

    parse_response = client.post(
        f"/api/v1/document-versions/{version_id}/parse",
        headers=auth_headers,
    )
    assert parse_response.status_code == 200
    return version_id


def _create_compare_run(client, auth_headers):
    """Create a full compare run with change items for testing export."""
    document_id = _create_project_and_document(
        client, auth_headers, project_name="Export Project", document_title="Export Spec"
    )

    source_payload = _build_compare_docx(
        body_paragraphs=[
            ("Requirements", "Heading 1"),
            ("The system shall support login.", None),
            ("The system shall write audit logs.", None),
        ]
    )
    target_payload = _build_compare_docx(
        body_paragraphs=[
            ("Requirements", "Heading 1"),
            ("The system shall support secure login with MFA.", None),
            ("The system shall write audit logs.", None),
            ("The system shall enforce session timeout.", None),
        ]
    )

    source_id = _upload_and_parse(
        client, auth_headers, document_id=document_id, version_label="v1.0", payload=source_payload
    )
    target_id = _upload_and_parse(
        client, auth_headers, document_id=document_id, version_label="v2.0", payload=target_payload
    )

    response = client.post(
        f"/api/v1/documents/{document_id}/compare-runs",
        json={"source_version_id": source_id, "target_version_id": target_id},
        headers=auth_headers,
    )
    assert response.status_code == 201
    return response.json()["data"]


def test_export_docx_returns_valid_docx_file(client, auth_headers):
    compare_run = _create_compare_run(client, auth_headers)

    response = client.get(
        f"/api/v1/compare-runs/{compare_run['id']}/export/docx",
        headers=auth_headers,
    )

    assert response.status_code == 200
    assert "application/vnd.openxmlformats-officedocument.wordprocessingml.document" in response.headers["content-type"]
    assert "attachment" in response.headers.get("content-disposition", "")
    assert f"CR-{compare_run['id']:04d}" in response.headers["content-disposition"]

    # Verify it's a valid DOCX by parsing it
    docx_file = DocxDocument(BytesIO(response.content))
    full_text = "\n".join(p.text for p in docx_file.paragraphs)

    assert "Redline Review Report" in full_text
    assert "Export Spec" in full_text
    assert "v1.0" in full_text
    assert "v2.0" in full_text
    assert "Change Summary" in full_text
    assert "Change Items" in full_text


def test_export_docx_includes_summary_text_when_provided(client, auth_headers):
    compare_run = _create_compare_run(client, auth_headers)

    response = client.get(
        f"/api/v1/compare-runs/{compare_run['id']}/export/docx",
        params={"summary_text": "This is a custom executive summary for the report."},
        headers=auth_headers,
    )

    assert response.status_code == 200
    docx_file = DocxDocument(BytesIO(response.content))
    full_text = "\n".join(p.text for p in docx_file.paragraphs)

    assert "Executive Summary" in full_text
    assert "custom executive summary" in full_text


def test_export_docx_accepts_summary_text_in_post_body(client, auth_headers):
    compare_run = _create_compare_run(client, auth_headers)

    response = client.post(
        f"/api/v1/compare-runs/{compare_run['id']}/export/docx",
        json={"summary_text": "This summary is sent in the request body."},
        headers=auth_headers,
    )

    assert response.status_code == 200
    docx_file = DocxDocument(BytesIO(response.content))
    full_text = "\n".join(p.text for p in docx_file.paragraphs)

    assert "Executive Summary" in full_text
    assert "sent in the request body" in full_text


def test_export_docx_requires_authentication(client, auth_headers):
    compare_run = _create_compare_run(client, auth_headers)

    response = client.get(
        f"/api/v1/compare-runs/{compare_run['id']}/export/docx",
    )

    assert response.status_code == 401


def test_export_docx_sanitizes_xml_control_characters_and_caps_summary_text(
    client,
    auth_headers,
    session_factory,
):
    from sqlalchemy import select
    from app.models import AIReviewDraft, ChangeItem, ReviewComment, User

    compare_run = _create_compare_run(client, auth_headers)
    compare_run_id = compare_run["id"]

    with session_factory() as session:
        user = session.scalar(select(User).order_by(User.id))
        change_item = session.scalar(
            select(ChangeItem).where(ChangeItem.compare_run_id == compare_run_id).order_by(ChangeItem.id)
        )
        assert user is not None
        assert change_item is not None
        # Postgres text columns reject NUL (0x00), so data written to the database uses \x01,
        # which XML 1.0 also forbids. The request-only summary_text below still covers \x00.
        change_item.section_title = "Section\x01 Title\x0c"
        change_item.old_content = "Old\x0b content\x1f text"
        change_item.new_content = "New\x01 content\x0c text"
        change_item.summary = "Summary\x07 note"
        session.add(
            AIReviewDraft(
                change_item_id=change_item.id,
                explanation="AI\x01 explanation\x0c text",
                risk_level="high",
                draft_comment="Draft\x0b comment\x1f",
                generation_status="generated",
                provider_used="gemini",
            )
        )
        session.add(
            ReviewComment(
                change_item_id=change_item.id,
                author_user_id=user.id,
                content="Reviewer\x01 comment\x0c body",
            )
        )
        session.commit()

    control_summary = "First\x00 line\x0c\nSecond\x0b line\x1f"
    response = client.post(
        f"/api/v1/compare-runs/{compare_run_id}/export/docx",
        json={"summary_text": control_summary},
        headers=auth_headers,
    )
    assert response.status_code == 200
    docx_file = DocxDocument(BytesIO(response.content))
    full_text = "\n".join(p.text for p in docx_file.paragraphs)
    assert "First line" in full_text
    assert "Second line" in full_text
    assert "Reviewer comment body" in full_text

    # Review report export must also sanitize XML control characters
    report_response = client.get(
        f"/api/v1/contract-compare-runs/{compare_run_id}/export-review-report",
        headers=auth_headers,
    )
    assert report_response.status_code == 200
    report_doc = DocxDocument(BytesIO(report_response.content))
    report_text = "\n".join(p.text for p in report_doc.paragraphs)
    assert "Section Title" in report_text
    assert "Reviewer comment body" in report_text

    # Line cap (500 lines max)
    many_lines = "\n".join(f"SummaryLine {idx}" for idx in range(650))
    capped_response = client.post(
        f"/api/v1/compare-runs/{compare_run_id}/export/docx",
        json={"summary_text": many_lines},
        headers=auth_headers,
    )
    assert capped_response.status_code == 200
    capped_doc = DocxDocument(BytesIO(capped_response.content))
    capped_text = "\n".join(p.text for p in capped_doc.paragraphs)
    assert "SummaryLine 499" in capped_text
    assert "SummaryLine 500" not in capped_text

    # Length cap (> 50,000 chars rejected with 422)
    oversized_post = client.post(
        f"/api/v1/compare-runs/{compare_run_id}/export/docx",
        json={"summary_text": "x" * 50_001},
        headers=auth_headers,
    )
    assert oversized_post.status_code == 422

    oversized_get = client.get(
        f"/api/v1/compare-runs/{compare_run_id}/export/docx",
        params={"summary_text": "x" * 50_001},
        headers=auth_headers,
    )
    assert oversized_get.status_code == 422


def test_export_docx_table_rows_do_not_mutate_normal_style_font_size(client, auth_headers):
    from docx.shared import Pt

    compare_run = _create_compare_run(client, auth_headers)
    response = client.get(
        f"/api/v1/compare-runs/{compare_run['id']}/export/docx",
        headers=auth_headers,
    )
    assert response.status_code == 200
    docx_file = DocxDocument(BytesIO(response.content))

    assert docx_file.styles["Normal"].font.size == Pt(10)
    assert len(docx_file.tables) >= 1
    data_row = docx_file.tables[0].rows[1]
    assert any(
        run.font.size == Pt(9)
        for cell in data_row.cells
        for paragraph in cell.paragraphs
        for run in paragraph.runs
    )


def test_export_docx_and_review_report_sort_change_items_and_comments_deterministically(
    client,
    auth_headers,
    session_factory,
    monkeypatch,
):
    from datetime import UTC, datetime
    from types import SimpleNamespace
    from app.services import export_docx as export_docx_service
    from app.services import review_export as review_export_service

    # 1. Verify review_export._add_change_section sorts review_comments by id even when unordered
    doc = DocxDocument()
    unordered_comments = [
        SimpleNamespace(id=30, author=SimpleNamespace(display_name="Alice"), author_user_id=1, content="Third comment"),
        SimpleNamespace(id=10, author=SimpleNamespace(display_name="Bob"), author_user_id=2, content="First comment"),
        SimpleNamespace(id=20, author=SimpleNamespace(display_name="Cara"), author_user_id=3, content="Second comment"),
    ]
    fake_item = SimpleNamespace(
        id=5,
        section_title="Clause 1",
        change_type="modified",
        review_status="open",
        summary=None,
        old_content="Old",
        new_content="New",
        ai_review_draft=None,
        review_comments=unordered_comments,
    )
    review_export_service._add_change_section(doc, 1, fake_item)
    report_text = "\n".join(p.text for p in doc.paragraphs)
    assert report_text.index("First comment") < report_text.index("Second comment") < report_text.index("Third comment")

    # 2. Verify export_docx sorts review_comments by id even if DB returns them unordered
    compare_run = _create_compare_run(client, auth_headers)
    compare_run_id = compare_run["id"]

    with session_factory() as session:
        real_scalars = session.scalars

        def scalars_with_reversed_comments(stmt, *args, **kwargs):
            result = real_scalars(stmt, *args, **kwargs)
            items = result.all()
            if items and hasattr(items[0], "review_comments"):
                now = datetime.now(UTC)
                fake_comments = [
                    SimpleNamespace(id=30, author=SimpleNamespace(display_name="Alice"), author_user_id=1, content="DOCX Third", created_at=now),
                    SimpleNamespace(id=10, author=SimpleNamespace(display_name="Bob"), author_user_id=2, content="DOCX First", created_at=now),
                    SimpleNamespace(id=20, author=SimpleNamespace(display_name="Cara"), author_user_id=3, content="DOCX Second", created_at=now),
                ]
                items[0].__dict__["review_comments"] = fake_comments
            return SimpleNamespace(all=lambda: items)

        monkeypatch.setattr(session, "scalars", scalars_with_reversed_comments)
        buffer = export_docx_service.generate_compare_run_docx(session, compare_run_id)

    exported_doc = DocxDocument(buffer)
    exported_text = "\n".join(p.text for p in exported_doc.paragraphs)
    assert exported_text.index("DOCX First") < exported_text.index("DOCX Second") < exported_text.index("DOCX Third")


def test_export_review_report_auth_access_and_docx_contents(
    client,
    auth_headers,
    register_user,
    session_factory,
):
    from sqlalchemy import select
    from app.models import AIReviewDraft, ChangeItem, ReviewComment, User

    compare_run = _create_compare_run(client, auth_headers)
    compare_run_id = compare_run["id"]
    outsider = register_user(email="export-report-outsider@example.com", display_name="Outsider")

    # Unauthenticated -> 401
    unauth = client.get(f"/api/v1/contract-compare-runs/{compare_run_id}/export-review-report")
    assert unauth.status_code == 401

    # Outsider -> 404 with resource-specific detail
    forbidden = client.get(
        f"/api/v1/contract-compare-runs/{compare_run_id}/export-review-report",
        headers=outsider["headers"],
    )
    assert forbidden.status_code == 404
    assert forbidden.json()["detail"] == "Compare run not found"

    with session_factory() as session:
        user = session.scalar(select(User).order_by(User.id))
        change_item = session.scalar(
            select(ChangeItem).where(ChangeItem.compare_run_id == compare_run_id).order_by(ChangeItem.id)
        )
        assert user is not None and change_item is not None
        session.add(
            AIReviewDraft(
                change_item_id=change_item.id,
                explanation="MFA tightens authentication controls.",
                risk_level="medium",
                draft_comment="Verify MFA rollout window.",
                generation_status="generated",
                provider_used="gemini",
            )
        )
        session.add(
            ReviewComment(
                change_item_id=change_item.id,
                author_user_id=user.id,
                content="Approved pending security sign-off.",
            )
        )
        session.commit()

    response = client.get(
        f"/api/v1/contract-compare-runs/{compare_run_id}/export-review-report",
        headers=auth_headers,
    )
    assert response.status_code == 200
    assert "application/vnd.openxmlformats-officedocument.wordprocessingml.document" in response.headers["content-type"]
    assert "attachment" in response.headers.get("content-disposition", "")

    report_doc = DocxDocument(BytesIO(response.content))
    full_text = "\n".join(p.text for p in report_doc.paragraphs)
    assert "Review Summary Report" in full_text
    assert "Export Spec" in full_text
    assert "v1.0" in full_text
    assert "v2.0" in full_text
    assert "MFA tightens authentication controls." in full_text
    assert "Approved pending security sign-off." in full_text
