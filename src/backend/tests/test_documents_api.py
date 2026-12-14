from io import BytesIO
from pathlib import Path

import fitz
import pytest
from docx import Document as DocxDocument
from sqlalchemy import select

from app.models import DocumentBlock, DocumentParseRun, DocumentSurface, DocumentVersion
from app.services import documents as document_service
from app.services import upload_storage
from tests.test_upload_storage import _enable_fake_object_storage


def _build_docx_bytes(paragraphs: list[tuple[str, str | None]]) -> bytes:
    document = DocxDocument()
    for text, style in paragraphs:
        paragraph = document.add_paragraph(text)
        if style is not None:
            paragraph.style = style

    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _build_pdf_bytes() -> bytes:
    document = fitz.open()
    page = document.new_page(width=612, height=792)
    page.insert_text((72, 72), "1. Definitions\nAgreement means this contract.", fontsize=11)
    payload = document.tobytes()
    document.close()
    return payload


def test_document_crud_flow(client, auth_headers):
    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Document Demo", "description": "CRUD parent"},
        headers=auth_headers,
    )
    project_id = project_response.json()["data"]["id"]

    create_response = client.post(
        f"/api/v1/projects/{project_id}/documents",
        json={
            "title": "Software Requirements Specification",
            "document_type": "SRS",
            "description": "Current demo document",
        },
        headers=auth_headers,
    )

    assert create_response.status_code == 201
    created_document = create_response.json()["data"]
    document_id = created_document["id"]
    assert created_document["title"] == "Software Requirements Specification"

    list_response = client.get(f"/api/v1/projects/{project_id}/documents", headers=auth_headers)
    assert list_response.status_code == 200
    assert len(list_response.json()["data"]) == 1

    detail_response = client.get(f"/api/v1/documents/{document_id}", headers=auth_headers)
    assert detail_response.status_code == 200
    assert detail_response.json()["data"]["document_type"] == "SRS"

    update_response = client.patch(
        f"/api/v1/documents/{document_id}",
        json={"title": "Updated SRS", "description": "Updated description"},
        headers=auth_headers,
    )
    assert update_response.status_code == 200
    assert update_response.json()["data"]["title"] == "Updated SRS"

    delete_response = client.delete(f"/api/v1/documents/{document_id}", headers=auth_headers)
    assert delete_response.status_code == 204

    missing_response = client.get(f"/api/v1/documents/{document_id}", headers=auth_headers)
    assert missing_response.status_code == 404


def test_document_version_crud_flow(client, seeded_users, auth_headers):
    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Version Demo", "description": "Version parent"},
        headers=auth_headers,
    )
    project_id = project_response.json()["data"]["id"]
    document_response = client.post(
        f"/api/v1/projects/{project_id}/documents",
        json={
            "title": "Design Spec",
            "document_type": "SPEC",
            "description": "Design baseline",
        },
        headers=auth_headers,
    )
    document_id = document_response.json()["data"]["id"]

    create_response = client.post(
        f"/api/v1/documents/{document_id}/versions",
        files={"file": ("design-v1.docx", _build_docx_bytes([("Placeholder", None)]), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        data={"version_label": "v1.0", "notes": "Initial version", "actor_user_id": seeded_users[0].id},
        headers=auth_headers,
    )
    assert create_response.status_code == 201
    created_version = create_response.json()["data"]
    version_id = created_version["id"]
    assert created_version["version_label"] == "v1.0"
    assert created_version["parse_status"] == "pending"

    list_response = client.get(f"/api/v1/documents/{document_id}/versions", headers=auth_headers)
    assert list_response.status_code == 200
    assert len(list_response.json()["data"]) == 1

    detail_response = client.get(f"/api/v1/document-versions/{version_id}", headers=auth_headers)
    assert detail_response.status_code == 200
    assert detail_response.json()["data"]["file_name"] == "design-v1.docx"

    update_response = client.patch(
        f"/api/v1/document-versions/{version_id}",
        json={"notes": "Updated notes"},
        headers=auth_headers,
    )
    assert update_response.status_code == 200
    assert update_response.json()["data"]["notes"] == "Updated notes"
    assert update_response.json()["data"]["parse_status"] == "pending"

    delete_response = client.delete(f"/api/v1/document-versions/{version_id}", headers=auth_headers)
    assert delete_response.status_code == 204

    missing_response = client.get(f"/api/v1/document-versions/{version_id}", headers=auth_headers)
    assert missing_response.status_code == 404


def test_update_document_version_rejects_parse_status_mutation(client, seeded_users, auth_headers):
    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Parse Status Guard", "description": "Parser truth is server-owned"},
        headers=auth_headers,
    )
    project_id = project_response.json()["data"]["id"]
    document_response = client.post(
        f"/api/v1/projects/{project_id}/documents",
        json={
            "title": "Guarded Version",
            "document_type": "SPEC",
            "description": "Parse status target",
        },
        headers=auth_headers,
    )
    document_id = document_response.json()["data"]["id"]

    create_response = client.post(
        f"/api/v1/documents/{document_id}/versions",
        files={
            "file": (
                "guarded-v1.docx",
                _build_docx_bytes([("Placeholder", None)]),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        data={"version_label": "v1.0", "actor_user_id": seeded_users[0].id},
        headers=auth_headers,
    )
    assert create_response.status_code == 201
    version_id = create_response.json()["data"]["id"]

    update_response = client.patch(
        f"/api/v1/document-versions/{version_id}",
        json={"parse_status": "parsed"},
        headers=auth_headers,
    )

    assert update_response.status_code == 422

    detail_response = client.get(f"/api/v1/document-versions/{version_id}", headers=auth_headers)
    assert detail_response.status_code == 200
    assert detail_response.json()["data"]["parse_status"] == "pending"


def test_delete_document_version_preserves_file_when_db_commit_fails(
    client,
    auth_headers,
    session_factory,
    monkeypatch,
):
    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Delete Rollback Demo", "description": "File consistency"},
        headers=auth_headers,
    )
    project_id = project_response.json()["data"]["id"]
    document_response = client.post(
        f"/api/v1/projects/{project_id}/documents",
        json={
            "title": "Rollback Spec",
            "document_type": "SPEC",
            "description": "Delete rollback target",
        },
        headers=auth_headers,
    )
    document_id = document_response.json()["data"]["id"]

    create_response = client.post(
        f"/api/v1/documents/{document_id}/versions",
        files={
            "file": (
                "rollback-v1.docx",
                _build_docx_bytes([("Placeholder", None)]),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        data={"version_label": "v1.0"},
        headers=auth_headers,
    )
    assert create_response.status_code == 201
    payload = create_response.json()["data"]
    version_id = payload["id"]
    file_path = document_service.resolve_stored_upload_path(payload["file_path"])
    assert file_path.exists()

    with session_factory() as session:
        version = session.get(DocumentVersion, version_id)
        assert version is not None

        def fail_commit():
            raise RuntimeError("simulated commit failure")

        monkeypatch.setattr(session, "commit", fail_commit)

        with pytest.raises(RuntimeError, match="simulated commit failure"):
            document_service.delete_document_version(session, version)
        session.rollback()

    assert file_path.exists()
    with session_factory() as session:
        assert session.get(DocumentVersion, version_id) is not None


def test_document_version_upload_accepts_pdf_file(client, auth_headers):
    project_response = client.post(
        "/api/v1/projects",
        json={"name": "PDF Upload Demo", "description": "PDF upload parent"},
        headers=auth_headers,
    )
    project_id = project_response.json()["data"]["id"]
    document_response = client.post(
        f"/api/v1/projects/{project_id}/documents",
        json={
            "title": "PDF Contract",
            "document_type": "CONTRACT",
            "description": "PDF upload target",
        },
        headers=auth_headers,
    )
    document_id = document_response.json()["data"]["id"]

    create_response = client.post(
        f"/api/v1/documents/{document_id}/versions",
        files={"file": ("contract-v1.pdf", _build_pdf_bytes(), "application/pdf")},
        data={"version_label": "v1.0", "notes": "PDF draft"},
        headers=auth_headers,
    )

    assert create_response.status_code == 201
    payload = create_response.json()["data"]
    assert payload["file_name"] == "contract-v1.pdf"
    assert payload["file_path"].endswith(".pdf")
    assert payload["parse_status"] == "pending"


def test_document_version_upload_and_parse_round_trips_object_storage(client, auth_headers, monkeypatch):
    fake_client = _enable_fake_object_storage(monkeypatch)
    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Object Storage Upload", "description": "Durable storage"},
        headers=auth_headers,
    )
    project_id = project_response.json()["data"]["id"]
    document_response = client.post(
        f"/api/v1/projects/{project_id}/documents",
        json={
            "title": "Object Storage Contract",
            "document_type": "CONTRACT",
            "description": "Object storage parse target",
        },
        headers=auth_headers,
    )
    document_id = document_response.json()["data"]["id"]

    create_response = client.post(
        f"/api/v1/documents/{document_id}/versions",
        files={
            "file": (
                "object-storage-v1.docx",
                _build_docx_bytes(
                    [
                        ("Confidentiality", "Heading 1"),
                        ("The receiving party must protect information.", None),
                    ]
                ),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        data={"version_label": "v1.0"},
        headers=auth_headers,
    )

    assert create_response.status_code == 201
    payload = create_response.json()["data"]
    stored_key = payload["file_path"]
    assert stored_key.startswith(f"document-{document_id}/")
    assert ("redline-test", stored_key) in fake_client.objects
    assert not upload_storage.resolve_stored_upload_path(stored_key).exists()

    parse_response = client.post(
        f"/api/v1/document-versions/{payload['id']}/parse",
        headers=auth_headers,
    )

    assert parse_response.status_code == 200
    assert parse_response.json()["data"]["parse_status"] in {"parsed", "parsed_with_warnings"}


def test_document_version_upload_supports_external_uploads_dir(
    client,
    auth_headers,
    tmp_path,
    monkeypatch,
):
    external_uploads_dir = tmp_path / "mounted-uploads"
    monkeypatch.setattr(document_service.settings, "uploads_dir", str(external_uploads_dir), raising=False)

    project_response = client.post(
        "/api/v1/projects",
        json={"name": "External Uploads Demo", "description": "Mounted upload storage"},
        headers=auth_headers,
    )
    project_id = project_response.json()["data"]["id"]
    document_response = client.post(
        f"/api/v1/projects/{project_id}/documents",
        json={
            "title": "External Storage Contract",
            "document_type": "CONTRACT",
            "description": "Upload path target",
        },
        headers=auth_headers,
    )
    document_id = document_response.json()["data"]["id"]

    create_response = client.post(
        f"/api/v1/documents/{document_id}/versions",
        files={
            "file": (
                "external-v1.docx",
                _build_docx_bytes([("Storage", "Heading 1"), ("Files live outside the backend root.", None)]),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        data={"version_label": "v1.0"},
        headers=auth_headers,
    )

    assert create_response.status_code == 201
    payload = create_response.json()["data"]
    assert not Path(payload["file_path"]).is_absolute()
    assert (external_uploads_dir / payload["file_path"]).exists()

    parse_response = client.post(
        f"/api/v1/document-versions/{payload['id']}/parse",
        headers=auth_headers,
    )
    assert parse_response.status_code == 200
    assert parse_response.json()["data"]["parse_status"] == "parsed"

    delete_response = client.delete(
        f"/api/v1/document-versions/{payload['id']}",
        headers=auth_headers,
    )
    assert delete_response.status_code == 204
    assert not (external_uploads_dir / payload["file_path"]).exists()


def test_document_version_upload_rejects_files_above_configured_limit(
    client,
    auth_headers,
    tmp_path,
    monkeypatch,
):
    uploads_dir = tmp_path / "limited-uploads"
    monkeypatch.setattr(document_service.settings, "uploads_dir", str(uploads_dir), raising=False)
    monkeypatch.setattr(document_service.settings, "document_upload_max_bytes", 8, raising=False)

    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Upload Limit Demo", "description": "Reject large files"},
        headers=auth_headers,
    )
    project_id = project_response.json()["data"]["id"]
    document_response = client.post(
        f"/api/v1/projects/{project_id}/documents",
        json={
            "title": "Limited Upload Contract",
            "document_type": "CONTRACT",
            "description": "Upload limit target",
        },
        headers=auth_headers,
    )
    document_id = document_response.json()["data"]["id"]

    create_response = client.post(
        f"/api/v1/documents/{document_id}/versions",
        files={
            "file": (
                "too-large.docx",
                b"123456789",
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        data={"version_label": "v1.0"},
        headers=auth_headers,
    )

    assert create_response.status_code == 413
    assert "Document upload must be smaller" in create_response.json()["detail"]
    assert [path for path in uploads_dir.rglob("*") if path.is_file()] == []


def test_document_version_upload_rejects_unsupported_file_suffix(client, auth_headers):
    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Unsupported Upload Demo", "description": "Upload validation parent"},
        headers=auth_headers,
    )
    project_id = project_response.json()["data"]["id"]
    document_response = client.post(
        f"/api/v1/projects/{project_id}/documents",
        json={
            "title": "Unsupported Contract",
            "document_type": "CONTRACT",
            "description": "Unsupported upload target",
        },
        headers=auth_headers,
    )
    document_id = document_response.json()["data"]["id"]

    create_response = client.post(
        f"/api/v1/documents/{document_id}/versions",
        files={"file": ("contract-v1.txt", b"plain text", "text/plain")},
        data={"version_label": "v1.0"},
        headers=auth_headers,
    )

    assert create_response.status_code == 422
    assert create_response.json()["detail"] == "Only .docx and .pdf files are supported"


def test_update_document_version_allows_version_label_changes(client, seeded_users, auth_headers):
    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Version Rename Demo", "description": "Version rename parent"},
        headers=auth_headers,
    )
    project_id = project_response.json()["data"]["id"]
    document_response = client.post(
        f"/api/v1/projects/{project_id}/documents",
        json={
            "title": "Rename Spec",
            "document_type": "SPEC",
            "description": "Rename target",
        },
        headers=auth_headers,
    )
    document_id = document_response.json()["data"]["id"]

    create_response = client.post(
        f"/api/v1/documents/{document_id}/versions",
        files={
            "file": (
                "rename-v1.docx",
                _build_docx_bytes([("Placeholder", None)]),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        data={"version_label": "v1.0", "notes": "Initial notes", "actor_user_id": seeded_users[0].id},
        headers=auth_headers,
    )
    version_id = create_response.json()["data"]["id"]

    update_response = client.patch(
        f"/api/v1/document-versions/{version_id}",
        json={"version_label": "v1.1", "notes": "Retitled version"},
        headers=auth_headers,
    )

    assert update_response.status_code == 200
    payload = update_response.json()["data"]
    assert payload["version_label"] == "v1.1"
    assert payload["notes"] == "Retitled version"
    assert payload["parse_status"] == "pending"


def test_update_document_version_rejects_duplicate_version_label(client, seeded_users, auth_headers):
    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Version Conflict Demo", "description": "Version conflict parent"},
        headers=auth_headers,
    )
    project_id = project_response.json()["data"]["id"]
    document_response = client.post(
        f"/api/v1/projects/{project_id}/documents",
        json={
            "title": "Conflict Spec",
            "document_type": "SPEC",
            "description": "Conflict target",
        },
        headers=auth_headers,
    )
    document_id = document_response.json()["data"]["id"]

    first_version_response = client.post(
        f"/api/v1/documents/{document_id}/versions",
        files={
            "file": (
                "conflict-v1.docx",
                _build_docx_bytes([("Placeholder", None)]),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        data={"version_label": "v1.0", "actor_user_id": seeded_users[0].id},
        headers=auth_headers,
    )
    second_version_response = client.post(
        f"/api/v1/documents/{document_id}/versions",
        files={
            "file": (
                "conflict-v2.docx",
                _build_docx_bytes([("Placeholder", None)]),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        data={"version_label": "v2.0", "actor_user_id": seeded_users[0].id},
        headers=auth_headers,
    )

    update_response = client.patch(
        f"/api/v1/document-versions/{second_version_response.json()['data']['id']}",
        json={"version_label": first_version_response.json()["data"]["version_label"]},
        headers=auth_headers,
    )

    assert update_response.status_code == 409
    assert update_response.json()["detail"] == "Version already exists"


def test_update_document_version_rejects_blank_version_label(client, seeded_users, auth_headers):
    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Version Blank Label Demo", "description": "Version validation parent"},
        headers=auth_headers,
    )
    project_id = project_response.json()["data"]["id"]
    document_response = client.post(
        f"/api/v1/projects/{project_id}/documents",
        json={
            "title": "Blank Label Spec",
            "document_type": "SPEC",
            "description": "Blank label target",
        },
        headers=auth_headers,
    )
    document_id = document_response.json()["data"]["id"]

    create_response = client.post(
        f"/api/v1/documents/{document_id}/versions",
        files={
            "file": (
                "blank-label-v1.docx",
                _build_docx_bytes([("Placeholder", None)]),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        data={"version_label": "v1.0", "actor_user_id": seeded_users[0].id},
        headers=auth_headers,
    )
    version_id = create_response.json()["data"]["id"]

    update_response = client.patch(
        f"/api/v1/document-versions/{version_id}",
        json={"version_label": "   "},
        headers=auth_headers,
    )

    assert update_response.status_code == 422


def test_document_version_parse_flow(client, auth_headers, session_factory):
    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Parse Demo", "description": "Parser parent"},
        headers=auth_headers,
    )
    project_id = project_response.json()["data"]["id"]
    document_response = client.post(
        f"/api/v1/projects/{project_id}/documents",
        json={
            "title": "Parser Spec",
            "document_type": "SPEC",
            "description": "Parser target document",
        },
        headers=auth_headers,
    )
    document_id = document_response.json()["data"]["id"]

    docx_bytes = _build_docx_bytes(
        [
            ("Introduction", "Heading 1"),
            ("This document describes parser flow.", None),
            ("- Keep it deterministic", None),
        ]
    )
    create_response = client.post(
        f"/api/v1/documents/{document_id}/versions",
        files={
            "file": (
                "parser-v1.docx",
                docx_bytes,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        data={"version_label": "v1.0", "notes": "Ready to parse"},
        headers=auth_headers,
    )
    assert create_response.status_code == 201
    version_id = create_response.json()["data"]["id"]

    parse_response = client.post(
        f"/api/v1/document-versions/{version_id}/parse",
        headers=auth_headers,
    )

    assert parse_response.status_code == 200
    payload = parse_response.json()["data"]
    assert payload["parse_status"] == "parsed"
    assert payload["parsed_snapshot"] is not None
    assert payload["active_parse_run_id"] is not None
    assert payload["warning_count"] == 0
    assert payload["parser_version"] == "v1"

    with session_factory() as session:
        version = session.get(DocumentVersion, version_id)
        parse_runs = list(
            session.scalars(
                select(DocumentParseRun)
                .where(DocumentParseRun.document_version_id == version_id)
                .order_by(DocumentParseRun.id)
            )
        )
        surfaces = list(
            session.scalars(
                select(DocumentSurface)
                .where(DocumentSurface.parse_run_id == version.active_parse_run_id)
                .order_by(DocumentSurface.logical_order_index)
            )
        )
        blocks = list(
            session.scalars(
                select(DocumentBlock)
                .where(DocumentBlock.document_version_id == version_id)
                .order_by(DocumentBlock.order_index)
            )
        )

    assert version is not None
    assert version.parse_status == "parsed"
    assert version.active_parse_run_id is not None
    assert [parse_run.status for parse_run in parse_runs] == ["parsed"]
    assert len(surfaces) == 1
    assert surfaces[0].surface_type == "body"
    assert [block.block_type for block in blocks] == ["heading", "paragraph", "list_item"]
    assert {block.parse_run_id for block in blocks} == {version.active_parse_run_id}
    assert {block.surface_id for block in blocks} == {surfaces[0].id}


def test_document_version_parse_failure_marks_failed(client, auth_headers, session_factory):
    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Parse Failure Demo", "description": "Parser parent"},
        headers=auth_headers,
    )
    project_id = project_response.json()["data"]["id"]
    document_response = client.post(
        f"/api/v1/projects/{project_id}/documents",
        json={
            "title": "Blank Parser Spec",
            "document_type": "SPEC",
            "description": "Blank parser target document",
        },
        headers=auth_headers,
    )
    document_id = document_response.json()["data"]["id"]

    blank_docx_bytes = _build_docx_bytes([("   ", None)])
    create_response = client.post(
        f"/api/v1/documents/{document_id}/versions",
        files={
            "file": (
                "blank-parser.docx",
                blank_docx_bytes,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        data={"version_label": "v1.0"},
        headers=auth_headers,
    )
    assert create_response.status_code == 201
    version_id = create_response.json()["data"]["id"]

    parse_response = client.post(
        f"/api/v1/document-versions/{version_id}/parse",
        headers=auth_headers,
    )

    assert parse_response.status_code == 422
    assert "no valid body blocks" in parse_response.json()["detail"]

    with session_factory() as session:
        version = session.get(DocumentVersion, version_id)
        parse_runs = list(
            session.scalars(
                select(DocumentParseRun)
                .where(DocumentParseRun.document_version_id == version_id)
                .order_by(DocumentParseRun.id)
            )
        )
        blocks = list(
            session.scalars(select(DocumentBlock).where(DocumentBlock.document_version_id == version_id))
        )

    assert version is not None
    assert version.parse_status == "failed"
    assert version.active_parse_run_id is None
    assert [parse_run.status for parse_run in parse_runs] == ["failed"]
    assert version.parsed_snapshot is None
    assert blocks == []


def test_list_document_versions_exposes_parser_workspace_fields(client, auth_headers, session_factory):
    document_id, version_id = None, None
    me_response = client.get("/api/v1/auth/me", headers=auth_headers)
    assert me_response.status_code == 200
    current_user = me_response.json()["data"]
    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Version List Parser Fields", "description": "Parser parent"},
        headers=auth_headers,
    )
    project_id = project_response.json()["data"]["id"]
    document_response = client.post(
        f"/api/v1/projects/{project_id}/documents",
        json={
            "title": "Version List Spec",
            "document_type": "SPEC",
            "description": "Version list parser fields target",
        },
        headers=auth_headers,
    )
    document_id = document_response.json()["data"]["id"]
    create_response = client.post(
        f"/api/v1/documents/{document_id}/versions",
        files={
            "file": (
                "version-list-parser.docx",
                _build_docx_bytes([("Overview", "Heading 1"), ("Body paragraph.", None)]),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        data={"version_label": "v1.0"},
        headers=auth_headers,
    )
    version_id = create_response.json()["data"]["id"]

    parse_response = client.post(
        f"/api/v1/document-versions/{version_id}/parse",
        headers=auth_headers,
    )
    assert parse_response.status_code == 200

    list_response = client.get(f"/api/v1/documents/{document_id}/versions", headers=auth_headers)

    assert list_response.status_code == 200
    payload = list_response.json()["data"]
    assert payload == [
        {
            "id": version_id,
            "document_id": document_id,
            "version_label": "v1.0",
            "file_name": "version-list-parser.docx",
            "file_path": payload[0]["file_path"],
            "uploaded_by_user_id": current_user["id"],
            "parse_status": "parsed",
            "active_parse_run_id": payload[0]["active_parse_run_id"],
            "parsed_snapshot": payload[0]["parsed_snapshot"],
            "uploaded_at": payload[0]["uploaded_at"],
            "notes": None,
            "uploaded_by_display_name": current_user["display_name"],
            "warning_count": 0,
            "parser_version": "v1",
        }
    ]


def test_document_routes_require_project_membership(client, auth_headers, register_user):
    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Restricted Docs", "description": "Membership enforcement"},
        headers=auth_headers,
    )
    project_id = project_response.json()["data"]["id"]

    document_response = client.post(
        f"/api/v1/projects/{project_id}/documents",
        json={
            "title": "Restricted Spec",
            "document_type": "SPEC",
            "description": "Only members can access",
        },
        headers=auth_headers,
    )
    document_id = document_response.json()["data"]["id"]

    outsider = register_user(email="docs-outsider@example.com", display_name="Docs Outsider")

    list_response = client.get(
        f"/api/v1/projects/{project_id}/documents",
        headers=outsider["headers"],
    )
    assert list_response.status_code == 404

    detail_response = client.get(f"/api/v1/documents/{document_id}", headers=outsider["headers"])
    assert detail_response.status_code == 404

    upload_response = client.post(
        f"/api/v1/documents/{document_id}/versions",
        files={
            "file": (
                "outsider.docx",
                _build_docx_bytes([("Placeholder", None)]),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        data={"version_label": "v9.9"},
        headers=outsider["headers"],
    )
    assert upload_response.status_code == 404


def test_document_version_upload_uses_authenticated_user_for_audit(client, seeded_users, auth_headers):
    me_response = client.get("/api/v1/auth/me", headers=auth_headers)
    assert me_response.status_code == 200
    current_user_id = me_response.json()["data"]["id"]

    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Audit Upload Demo", "description": "Upload audit parent"},
        headers=auth_headers,
    )
    project_id = project_response.json()["data"]["id"]

    document_response = client.post(
        f"/api/v1/projects/{project_id}/documents",
        json={
            "title": "Audit Spec",
            "document_type": "SPEC",
            "description": "Audit target",
        },
        headers=auth_headers,
    )
    document_id = document_response.json()["data"]["id"]

    create_response = client.post(
        f"/api/v1/documents/{document_id}/versions",
        files={
            "file": (
                "audit-v1.docx",
                _build_docx_bytes([("Placeholder", None)]),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        data={"version_label": "v1.0", "actor_user_id": seeded_users[0].id},
        headers=auth_headers,
    )
    assert create_response.status_code == 201
    payload = create_response.json()["data"]
    assert payload["uploaded_by_user_id"] == current_user_id
    assert payload["uploaded_by_user_id"] != seeded_users[0].id


def test_upload_rejects_invalid_magic_bytes_and_empty_files(client, auth_headers, monkeypatch, tmp_path):
    uploads_dir = tmp_path / "magic-uploads"
    monkeypatch.setattr(document_service.settings, "uploads_dir", str(uploads_dir), raising=False)

    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Magic Bytes Project", "description": "Upload security"},
        headers=auth_headers,
    )
    project_id = project_response.json()["data"]["id"]
    document_response = client.post(
        f"/api/v1/projects/{project_id}/documents",
        json={"title": "Security Spec", "document_type": "CONTRACT", "description": "Test"},
        headers=auth_headers,
    )
    document_id = document_response.json()["data"]["id"]

    # Empty .docx and .pdf rejected
    empty_docx = client.post(
        f"/api/v1/documents/{document_id}/versions",
        files={"file": ("empty.docx", b"", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        data={"version_label": "empty-docx"},
        headers=auth_headers,
    )
    assert empty_docx.status_code == 422

    empty_pdf = client.post(
        f"/api/v1/documents/{document_id}/versions",
        files={"file": ("empty.pdf", b"", "application/pdf")},
        data={"version_label": "empty-pdf"},
        headers=auth_headers,
    )
    assert empty_pdf.status_code == 422

    # Spoofed .docx (PDF bytes or HTML) rejected
    spoofed_docx = client.post(
        f"/api/v1/documents/{document_id}/versions",
        files={"file": ("evil.docx", b"%PDF-1.4\nnot-a-docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        data={"version_label": "spoofed-docx"},
        headers=auth_headers,
    )
    assert spoofed_docx.status_code == 422

    # Spoofed .pdf (ZIP/text bytes) rejected
    spoofed_pdf = client.post(
        f"/api/v1/documents/{document_id}/versions",
        files={"file": ("evil.pdf", b"PK\x03\x04not-a-pdf", "application/pdf")},
        data={"version_label": "spoofed-pdf"},
        headers=auth_headers,
    )
    assert spoofed_pdf.status_code == 422

    # Ensure rejected uploads left no orphan files behind
    assert [path for path in uploads_dir.rglob("*") if path.is_file()] == []

    # Long filename (>255 chars) preserves .pdf extension and validates %PDF-
    long_pdf_name = ("contract-" * 30) + ".pdf"
    assert len(long_pdf_name) > 255
    long_pdf = client.post(
        f"/api/v1/documents/{document_id}/versions",
        files={"file": (long_pdf_name, _build_pdf_bytes(), "text/html")},
        data={"version_label": "long-pdf"},
        headers=auth_headers,
    )
    assert long_pdf.status_code == 201
    long_payload = long_pdf.json()["data"]
    assert len(long_payload["file_name"]) == 255
    assert long_payload["file_name"].endswith(".pdf")
    assert long_payload["file_path"].endswith(".pdf")

    # Object storage receives server-mapped ContentType instead of client-supplied text/html
    fake_client = _enable_fake_object_storage(monkeypatch)
    s3_pdf = client.post(
        f"/api/v1/documents/{document_id}/versions",
        files={"file": ("untrusted-ct.pdf", _build_pdf_bytes(), "text/html")},
        data={"version_label": "s3-pdf"},
        headers=auth_headers,
    )
    assert s3_pdf.status_code == 201
    stored_key = s3_pdf.json()["data"]["file_path"]
    assert fake_client.objects[("redline-test", stored_key)][1] == "application/pdf"


def test_delete_document_and_project_removes_stored_files(client, auth_headers, tmp_path, monkeypatch):
    uploads_dir = tmp_path / "orphan-cleanup-uploads"
    monkeypatch.setattr(document_service.settings, "uploads_dir", str(uploads_dir), raising=False)

    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Orphan Cleanup Project", "description": "Delete cleans stored blobs"},
        headers=auth_headers,
    )
    project_id = project_response.json()["data"]["id"]

    doc1_resp = client.post(
        f"/api/v1/projects/{project_id}/documents",
        json={"title": "Doc One", "document_type": "CONTRACT"},
        headers=auth_headers,
    )
    doc1_id = doc1_resp.json()["data"]["id"]
    ver1_resp = client.post(
        f"/api/v1/documents/{doc1_id}/versions",
        files={"file": ("doc1.docx", _build_docx_bytes([("One", None)]), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        data={"version_label": "v1.0"},
        headers=auth_headers,
    )
    assert ver1_resp.status_code == 201
    ver1_path = document_service.resolve_stored_upload_path(ver1_resp.json()["data"]["file_path"])
    assert ver1_path.exists()

    # Delete document removes stored version files
    assert client.delete(f"/api/v1/documents/{doc1_id}", headers=auth_headers).status_code == 204
    assert not ver1_path.exists()

    # Create another document + version, then delete the whole project
    doc2_resp = client.post(
        f"/api/v1/projects/{project_id}/documents",
        json={"title": "Doc Two", "document_type": "CONTRACT"},
        headers=auth_headers,
    )
    doc2_id = doc2_resp.json()["data"]["id"]
    ver2_resp = client.post(
        f"/api/v1/documents/{doc2_id}/versions",
        files={"file": ("doc2.pdf", _build_pdf_bytes(), "application/pdf")},
        data={"version_label": "v1.0"},
        headers=auth_headers,
    )
    assert ver2_resp.status_code == 201
    ver2_path = document_service.resolve_stored_upload_path(ver2_resp.json()["data"]["file_path"])
    assert ver2_path.exists()

    assert client.delete(f"/api/v1/projects/{project_id}", headers=auth_headers).status_code == 204
    assert not ver2_path.exists()


def test_document_schemas_enforce_varchar_max_lengths_and_patch_null_guard(client, auth_headers):
    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Document Length Validation", "description": "Schema bounds"},
        headers=auth_headers,
    )
    assert project_response.status_code == 201
    project_id = project_response.json()["data"]["id"]

    for payload in (
        {"title": "t" * 256},
        {"title": "Valid Title", "document_type": "d" * 101},
        {"title": "Valid Title", "description": "x" * 1001},
    ):
        response = client.post(
            f"/api/v1/projects/{project_id}/documents",
            json=payload,
            headers=auth_headers,
        )
        assert response.status_code == 422

    create_response = client.post(
        f"/api/v1/projects/{project_id}/documents",
        json={
            "title": "t" * 255,
            "document_type": "d" * 100,
            "description": "x" * 1000,
        },
        headers=auth_headers,
    )
    assert create_response.status_code == 201
    document_id = create_response.json()["data"]["id"]

    for payload in (
        {"title": "t" * 256},
        {"document_type": "d" * 101},
        {"description": "x" * 1001},
        {"title": None},
    ):
        patch_response = client.patch(
            f"/api/v1/documents/{document_id}",
            json=payload,
            headers=auth_headers,
        )
        assert patch_response.status_code == 422

    partial_patch = client.patch(
        f"/api/v1/documents/{document_id}",
        json={"description": "Updated short description"},
        headers=auth_headers,
    )
    assert partial_patch.status_code == 200
    assert partial_patch.json()["data"]["title"] == "t" * 255
    assert partial_patch.json()["data"]["document_type"] == "d" * 100
    assert partial_patch.json()["data"]["description"] == "Updated short description"


def test_list_document_versions_query_count_is_constant(
    client,
    auth_headers,
    session_factory,
):
    from sqlalchemy import event

    from app.schemas.document_version import DocumentVersionRead

    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Version Query Count Project", "description": "Eager load versions"},
        headers=auth_headers,
    )
    assert project_response.status_code == 201
    project_id = project_response.json()["data"]["id"]

    document_response = client.post(
        f"/api/v1/projects/{project_id}/documents",
        json={"title": "Version Query Count Spec", "document_type": "SPEC"},
        headers=auth_headers,
    )
    assert document_response.status_code == 201
    document_id = document_response.json()["data"]["id"]

    for idx in range(5):
        create_resp = client.post(
            f"/api/v1/documents/{document_id}/versions",
            files={
                "file": (
                    f"v{idx + 1}.docx",
                    _build_docx_bytes([(f"Heading {idx + 1}", "Heading 1"), (f"Body {idx + 1}.", None)]),
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
            data={"version_label": f"v{idx + 1}.0"},
            headers=auth_headers,
        )
        assert create_resp.status_code == 201
        version_id = create_resp.json()["data"]["id"]
        parse_resp = client.post(f"/api/v1/document-versions/{version_id}/parse", headers=auth_headers)
        assert parse_resp.status_code == 200

    queries: list[str] = []
    engine = session_factory.kw["bind"]

    def _before_cursor_execute(conn, cursor, statement, parameters, context, executemany):
        queries.append(statement)

    with session_factory() as session:
        event.listen(engine, "before_cursor_execute", _before_cursor_execute)
        try:
            versions = document_service.list_document_versions(session, document_id)
            serialized = [
                DocumentVersionRead.model_validate(version).model_dump(mode="json")
                for version in versions
            ]
        finally:
            event.remove(engine, "before_cursor_execute", _before_cursor_execute)

    assert len(serialized) == 5
    assert all(item["uploaded_by_display_name"] == "Week 7 Tester" for item in serialized)
    assert all(item["parser_version"] == "v1" for item in serialized)
    assert len(queries) <= 6


def test_duplicate_document_version_create_and_update_return_409_even_on_commit_race(
    client,
    auth_headers,
    session_factory,
    monkeypatch,
):
    from fastapi import HTTPException, UploadFile
    from sqlalchemy.exc import IntegrityError

    from app.schemas.document_version import DocumentVersionUpdate

    project_id = client.post(
        "/api/v1/projects",
        json={"name": "Version Duplicate Race Project"},
        headers=auth_headers,
    ).json()["data"]["id"]
    document_id = client.post(
        f"/api/v1/projects/{project_id}/documents",
        json={"title": "Version Duplicate Spec", "document_type": "SPEC"},
        headers=auth_headers,
    ).json()["data"]["id"]

    docx_bytes = _build_docx_bytes([("Section 1", "Heading 1"), ("Body", None)])
    v1_resp = client.post(
        f"/api/v1/documents/{document_id}/versions",
        files={"file": ("v1.docx", docx_bytes, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        data={"version_label": "v1.0", "notes": "First"},
        headers=auth_headers,
    )
    assert v1_resp.status_code == 201
    v2_resp = client.post(
        f"/api/v1/documents/{document_id}/versions",
        files={"file": ("v2.docx", docx_bytes, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        data={"version_label": "v2.0", "notes": "Second"},
        headers=auth_headers,
    )
    assert v2_resp.status_code == 201
    v2_id = v2_resp.json()["data"]["id"]

    # Normal duplicate create and update return 409 and preserve existing rows
    dup_create = client.post(
        f"/api/v1/documents/{document_id}/versions",
        files={"file": ("v1-dup.docx", docx_bytes, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        data={"version_label": "v1.0", "notes": "Duplicate"},
        headers=auth_headers,
    )
    assert dup_create.status_code == 409
    assert dup_create.json()["detail"] == "Version already exists"

    dup_update = client.patch(
        f"/api/v1/document-versions/{v2_id}",
        json={"version_label": "v1.0"},
        headers=auth_headers,
    )
    assert dup_update.status_code == 409
    assert dup_update.json()["detail"] == "Version already exists"

    # Simulated commit-time race on create_document_version
    deleted_paths: list[str] = []
    real_delete = document_service.delete_stored_upload

    def _track_delete(stored_path: str) -> None:
        deleted_paths.append(stored_path)
        real_delete(stored_path)

    monkeypatch.setattr(document_service, "delete_stored_upload", _track_delete)

    with session_factory() as session:
        monkeypatch.setattr(session, "scalar", lambda *args, **kwargs: None)
        upload = UploadFile(filename="race.docx", file=BytesIO(docx_bytes))
        with pytest.raises(HTTPException) as exc_info:
            document_service.create_document_version(
                session,
                document_id=document_id,
                version_label="v1.0",
                notes="Race duplicate",
                actor_user_id=None,
                upload_file=upload,
            )
        assert exc_info.value.status_code == 409
        assert exc_info.value.detail == "Version already exists"
    assert len(deleted_paths) == 1

    # Simulated commit-time race on update_document_version
    with session_factory() as session:
        v2 = session.get(DocumentVersion, v2_id)
        assert v2 is not None
        monkeypatch.setattr(session, "scalar", lambda *args, **kwargs: None)
        with pytest.raises(HTTPException) as exc_info:
            document_service.update_document_version(
                session,
                v2,
                DocumentVersionUpdate(version_label="v1.0"),
            )
        assert exc_info.value.status_code == 409
        assert exc_info.value.detail == "Version already exists"

    # Existing row preserved after rollback
    with session_factory() as session:
        v2_after = session.get(DocumentVersion, v2_id)
        assert v2_after is not None
        assert v2_after.version_label == "v2.0"

    # Unrelated IntegrityError must not be swallowed
    with session_factory() as session:
        v2 = session.get(DocumentVersion, v2_id)
        assert v2 is not None

        def _raise_other():
            raise IntegrityError(
                "UPDATE document_versions",
                {},
                Exception("NOT NULL constraint failed: document_versions.file_name"),
            )

        monkeypatch.setattr(session, "commit", _raise_other)
        with pytest.raises(IntegrityError):
            document_service.update_document_version(
                session,
                v2,
                DocumentVersionUpdate(notes="Trigger unrelated error"),
            )


def test_notifications_use_project_name_for_contracts_documents_versions_and_compares(
    client,
    auth_headers,
    register_user,
    session_factory,
):
    from app.models import ProjectMember

    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Project Alpha", "description": "Notification project name check"},
        headers=auth_headers,
    )
    assert project_response.status_code == 201
    project_id = project_response.json()["data"]["id"]

    teammate = register_user(email="notif-member@example.com", display_name="Notif Member")
    with session_factory() as session:
        session.add(
            ProjectMember(
                project_id=project_id,
                user_id=teammate["user"]["id"],
                role="viewer",
            )
        )
        session.commit()

    docx_v1 = _build_docx_bytes([("1. Scope", "Heading 1"), ("Initial text.", None)])
    docx_v2 = _build_docx_bytes([("1. Scope", "Heading 1"), ("Revised text.", None)])

    # 1. Create contract + upload contract draft
    contract_resp = client.post(
        f"/api/v1/projects/{project_id}/contracts",
        json={"title": "Master Services Agreement", "contract_type": "MSA"},
        headers=auth_headers,
    )
    assert contract_resp.status_code == 201
    contract_id = contract_resp.json()["data"]["id"]

    draft_resp = client.post(
        f"/api/v1/contracts/{contract_id}/drafts",
        files={"file": ("msa-v1.docx", docx_v1, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        data={"draft_label": "draft-1"},
        headers=auth_headers,
    )
    assert draft_resp.status_code == 201

    # 2. Create document + upload two versions + start compare run
    doc_resp = client.post(
        f"/api/v1/projects/{project_id}/documents",
        json={"title": "Requirements Specification", "document_type": "SRS"},
        headers=auth_headers,
    )
    assert doc_resp.status_code == 201
    document_id = doc_resp.json()["data"]["id"]

    ver1_resp = client.post(
        f"/api/v1/documents/{document_id}/versions",
        files={"file": ("srs-v1.docx", docx_v1, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        data={"version_label": "v1.0"},
        headers=auth_headers,
    )
    assert ver1_resp.status_code == 201
    ver1_id = ver1_resp.json()["data"]["id"]

    ver2_resp = client.post(
        f"/api/v1/documents/{document_id}/versions",
        files={"file": ("srs-v2.docx", docx_v2, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        data={"version_label": "v2.0"},
        headers=auth_headers,
    )
    assert ver2_resp.status_code == 201
    ver2_id = ver2_resp.json()["data"]["id"]

    assert client.post(f"/api/v1/document-versions/{ver1_id}/parse", headers=auth_headers).status_code == 200
    assert client.post(f"/api/v1/document-versions/{ver2_id}/parse", headers=auth_headers).status_code == 200

    compare_resp = client.post(
        f"/api/v1/documents/{document_id}/compare-runs",
        json={"source_version_id": ver1_id, "target_version_id": ver2_id},
        headers=auth_headers,
    )
    assert compare_resp.status_code == 201

    notif_resp = client.get("/api/v1/notifications", headers=teammate["headers"])
    assert notif_resp.status_code == 200
    items = notif_resp.json()["data"]["items"]
    assert len(items) == 6
    assert {item["notification_type"] for item in items} == {
        "document_uploaded",
        "version_uploaded",
        "compare_started",
    }
    for item in items:
        assert item["project_name"] == "Project Alpha", f"Expected Project Alpha, got {item!r}"


def test_remaining_member_notifications_include_project_name_without_extra_project_query(
    client,
    auth_headers,
    register_user,
    session_factory,
):
    from sqlalchemy import event

    from app.models import ProjectMember
    from app.services import project_access as project_access_service

    project_id = client.post(
        "/api/v1/projects",
        json={"name": "Project Beta", "description": "All notifications carry project name"},
        headers=auth_headers,
    ).json()["data"]["id"]

    teammate = register_user(email="notif-beta@example.com", display_name="Notif Beta")
    with session_factory() as session:
        session.add(
            ProjectMember(
                project_id=project_id,
                user_id=teammate["user"]["id"],
                role="viewer",
            )
        )
        session.commit()

    doc_id = client.post(
        f"/api/v1/projects/{project_id}/documents",
        json={"title": "Beta Spec", "document_type": "SRS"},
        headers=auth_headers,
    ).json()["data"]["id"]

    # Verify reading document.project.name after ensure_document_access_or_404 adds 0 queries
    queries_after_access: list[str] = []
    engine = session_factory.kw["bind"]

    def _on_exec(conn, cursor, statement, parameters, context, executemany):
        queries_after_access.append(statement)

    with session_factory() as session:
        doc = project_access_service.ensure_document_access_or_404(session, doc_id, 1)
        event.listen(engine, "before_cursor_execute", _on_exec)
        try:
            resolved_project_name = doc.project.name
        finally:
            event.remove(engine, "before_cursor_execute", _on_exec)
    assert resolved_project_name == "Project Beta"
    assert queries_after_access == []

    # Trigger requirement, test case, review status, and review comment notifications
    req_id = client.post(
        f"/api/v1/projects/{project_id}/requirements",
        json={"document_id": doc_id, "requirement_code": "REQ-BETA-1", "title": "Beta Req"},
        headers=auth_headers,
    ).json()["data"]["id"]
    assert client.patch(
        f"/api/v1/requirements/{req_id}",
        json={"title": "Beta Req Updated"},
        headers=auth_headers,
    ).status_code == 200
    assert client.delete(f"/api/v1/requirements/{req_id}", headers=auth_headers).status_code == 204

    tc_id = client.post(
        f"/api/v1/projects/{project_id}/test-cases",
        json={"test_case_code": "TC-BETA-1", "title": "Beta TC"},
        headers=auth_headers,
    ).json()["data"]["id"]
    assert client.patch(
        f"/api/v1/test-cases/{tc_id}",
        json={"title": "Beta TC Updated"},
        headers=auth_headers,
    ).status_code == 200
    assert client.delete(f"/api/v1/test-cases/{tc_id}", headers=auth_headers).status_code == 204

    docx_v1 = _build_docx_bytes([("1. Term", "Heading 1"), ("Old term.", None)])
    docx_v2 = _build_docx_bytes([("1. Term", "Heading 1"), ("New term.", None)])
    v1_id = client.post(
        f"/api/v1/documents/{doc_id}/versions",
        files={"file": ("v1.docx", docx_v1, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        data={"version_label": "v1.0"},
        headers=auth_headers,
    ).json()["data"]["id"]
    v2_id = client.post(
        f"/api/v1/documents/{doc_id}/versions",
        files={"file": ("v2.docx", docx_v2, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        data={"version_label": "v2.0"},
        headers=auth_headers,
    ).json()["data"]["id"]
    assert client.post(f"/api/v1/document-versions/{v1_id}/parse", headers=auth_headers).status_code == 200
    assert client.post(f"/api/v1/document-versions/{v2_id}/parse", headers=auth_headers).status_code == 200
    compare_run_id = client.post(
        f"/api/v1/documents/{doc_id}/compare-runs",
        json={"source_version_id": v1_id, "target_version_id": v2_id},
        headers=auth_headers,
    ).json()["data"]["id"]
    change_item_id = client.get(
        f"/api/v1/compare-runs/{compare_run_id}/change-items",
        headers=auth_headers,
    ).json()["data"][0]["id"]
    assert client.patch(
        f"/api/v1/change-items/{change_item_id}",
        json={"review_status": "in_review"},
        headers=auth_headers,
    ).status_code == 200
    assert client.post(
        f"/api/v1/change-items/{change_item_id}/comments",
        json={"content": "Looks good"},
        headers=auth_headers,
    ).status_code == 201

    notif_resp = client.get("/api/v1/notifications", headers=teammate["headers"])
    assert notif_resp.status_code == 200
    items = notif_resp.json()["data"]["items"]
    assert len(items) == 12
    for item in items:
        assert item["project_name"] == "Project Beta", f"Expected Project Beta, got {item!r}"


def test_parse_document_version_logs_parse_error_and_returns_safe_detail(client, auth_headers, monkeypatch, caplog):
    import logging
    from app.services.document_parser import DocumentParseError

    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Document Parse Logging", "description": "Log DocumentParseError"},
        headers=auth_headers,
    )
    assert project_response.status_code == 201
    project_id = project_response.json()["data"]["id"]

    document_response = client.post(
        f"/api/v1/projects/{project_id}/documents",
        json={"title": "Parse Log Spec", "document_type": "SPEC", "description": "Parse error log"},
        headers=auth_headers,
    )
    assert document_response.status_code == 201
    document_id = document_response.json()["data"]["id"]

    version_response = client.post(
        f"/api/v1/documents/{document_id}/versions",
        files={
            "file": (
                "broken.docx",
                _build_docx_bytes([("Heading", "Heading 1"), ("Body", None)]),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        data={"version_label": "v1.0"},
        headers=auth_headers,
    )
    assert version_response.status_code == 201
    version_id = version_response.json()["data"]["id"]

    monkeypatch.setattr(
        document_service,
        "parse_document_version",
        lambda database, version: (_ for _ in ()).throw(DocumentParseError("DOCX contains invalid XML")),
    )

    with caplog.at_level(logging.ERROR, logger="app.api.routes.documents"):
        parse_response = client.post(
            f"/api/v1/document-versions/{version_id}/parse",
            headers=auth_headers,
        )

    assert parse_response.status_code == 422
    assert parse_response.json()["detail"] == "DOCX contains invalid XML"
    assert any(
        record.levelno == logging.ERROR and record.exc_info is not None
        for record in caplog.records
    )
