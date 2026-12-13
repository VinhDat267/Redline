from dataclasses import dataclass
from io import BytesIO

from docx import Document as DocxDocument


def _build_docx_bytes() -> bytes:
    document = DocxDocument()
    document.add_paragraph("Functional Requirements", style="Heading 1")
    document.add_paragraph("REQ-AUTH-001 The system shall require MFA for administrator login.")
    document.add_paragraph("REQ-AUDIT-002 The system shall retain audit logs for 365 days.")

    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _create_parsed_version(client, auth_headers) -> tuple[int, int, int]:
    project_response = client.post(
        "/api/v1/projects",
        json={"name": "AI Requirement Extraction", "description": "Candidate flow"},
        headers=auth_headers,
    )
    project_id = project_response.json()["data"]["id"]
    document_response = client.post(
        f"/api/v1/projects/{project_id}/documents",
        json={
            "title": "SRS",
            "document_type": "SRS",
            "description": "Requirement extraction target",
        },
        headers=auth_headers,
    )
    document_id = document_response.json()["data"]["id"]

    version_response = client.post(
        f"/api/v1/documents/{document_id}/versions",
        files={
            "file": (
                "srs-requirements.docx",
                _build_docx_bytes(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        data={"version_label": "v1.0"},
        headers=auth_headers,
    )
    version_id = version_response.json()["data"]["id"]

    parse_response = client.post(
        f"/api/v1/document-versions/{version_id}/parse",
        headers=auth_headers,
    )
    assert parse_response.status_code == 200
    return project_id, document_id, version_id


@dataclass(slots=True)
class FakeExtractionCandidate:
    requirement_code: str
    title: str
    description: str | None
    source_section: str | None
    source_block_key: str | None
    confidence: float | None


@dataclass(slots=True)
class FakeExtractionResult:
    candidates: list[FakeExtractionCandidate]
    provider_used: str
    fallback_used: bool
    error_message: str | None


class FakeRequirementExtractionAdapter:
    def generate_requirement_candidates(self, payload):
        assert payload["document_version_id"] > 0
        assert payload["parse_run_id"] > 0
        assert any("REQ-AUTH-001" in block["content"] for block in payload["blocks"])
        return FakeExtractionResult(
            candidates=[
                FakeExtractionCandidate(
                    requirement_code="REQ-AUTH-001",
                    title="Administrator MFA",
                    description="The system shall require MFA for administrator login.",
                    source_section="Functional Requirements",
                    source_block_key="body-main-block-0001",
                    confidence=0.91,
                ),
                FakeExtractionCandidate(
                    requirement_code="REQ-AUDIT-002",
                    title="Audit log retention",
                    description="The system shall retain audit logs for 365 days.",
                    source_section="Functional Requirements",
                    source_block_key="body-main-block-0002",
                    confidence=0.84,
                ),
            ],
            provider_used="fake",
            fallback_used=False,
            error_message=None,
        )


def test_generate_requirement_candidates_persists_ai_suggestions(client, auth_headers, monkeypatch):
    from app.services import requirement_candidates as candidate_service

    monkeypatch.setattr(candidate_service, "get_llm_adapter", lambda: FakeRequirementExtractionAdapter())
    _, _, version_id = _create_parsed_version(client, auth_headers)

    response = client.post(
        f"/api/v1/document-versions/{version_id}/requirement-candidates/generate",
        json={"force_regenerate": False},
        headers=auth_headers,
    )

    assert response.status_code == 200
    payload = response.json()["data"]
    assert payload["summary"] == {
        "total": 2,
        "pending": 2,
        "accepted": 0,
        "rejected": 0,
    }
    assert payload["provider_used"] == "fake"
    assert payload["fallback_used"] is False
    assert [candidate["requirement_code"] for candidate in payload["candidates"]] == [
        "REQ-AUTH-001",
        "REQ-AUDIT-002",
    ]
    assert payload["candidates"][0]["status"] == "pending"
    assert payload["candidates"][0]["source_block_key"] == "body-main-block-0001"
    assert payload["candidates"][0]["accepted_requirement_id"] is None

    list_response = client.get(
        f"/api/v1/document-versions/{version_id}/requirement-candidates",
        headers=auth_headers,
    )
    assert list_response.status_code == 200
    assert [candidate["requirement_code"] for candidate in list_response.json()["data"]["candidates"]] == [
        "REQ-AUTH-001",
        "REQ-AUDIT-002",
    ]


def test_accept_and_reject_requirement_candidates_update_truth_safely(client, auth_headers, monkeypatch):
    from app.services import requirement_candidates as candidate_service

    monkeypatch.setattr(candidate_service, "get_llm_adapter", lambda: FakeRequirementExtractionAdapter())
    project_id, _, version_id = _create_parsed_version(client, auth_headers)

    generate_response = client.post(
        f"/api/v1/document-versions/{version_id}/requirement-candidates/generate",
        json={"force_regenerate": False},
        headers=auth_headers,
    )
    candidates = generate_response.json()["data"]["candidates"]
    accepted_candidate_id = candidates[0]["id"]
    rejected_candidate_id = candidates[1]["id"]

    accept_response = client.post(
        f"/api/v1/requirement-candidates/{accepted_candidate_id}/accept",
        headers=auth_headers,
    )

    assert accept_response.status_code == 200
    accepted_candidate = accept_response.json()["data"]
    assert accepted_candidate["status"] == "accepted"
    assert accepted_candidate["accepted_requirement_id"] is not None

    duplicate_accept_response = client.post(
        f"/api/v1/requirement-candidates/{accepted_candidate_id}/accept",
        headers=auth_headers,
    )
    assert duplicate_accept_response.status_code == 200
    assert duplicate_accept_response.json()["data"]["accepted_requirement_id"] == accepted_candidate["accepted_requirement_id"]

    reject_response = client.post(
        f"/api/v1/requirement-candidates/{rejected_candidate_id}/reject",
        json={"reason": "Not in final demo scope"},
        headers=auth_headers,
    )
    assert reject_response.status_code == 200
    assert reject_response.json()["data"]["status"] == "rejected"
    assert reject_response.json()["data"]["rejection_reason"] == "Not in final demo scope"

    project_requirements_response = client.get(
        f"/api/v1/projects/{project_id}/requirements",
        headers=auth_headers,
    )
    assert project_requirements_response.status_code == 200
    assert [item["requirement_code"] for item in project_requirements_response.json()["data"]] == [
        "REQ-AUTH-001"
    ]


def test_generate_requirement_candidates_requires_parsed_version(client, auth_headers, monkeypatch):
    from app.services import requirement_candidates as candidate_service

    monkeypatch.setattr(candidate_service, "get_llm_adapter", lambda: FakeRequirementExtractionAdapter())
    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Unparsed Candidate Guard", "description": "No parse yet"},
        headers=auth_headers,
    )
    project_id = project_response.json()["data"]["id"]
    document_response = client.post(
        f"/api/v1/projects/{project_id}/documents",
        json={"title": "Unparsed SRS", "document_type": "SRS"},
        headers=auth_headers,
    )
    document_id = document_response.json()["data"]["id"]
    version_response = client.post(
        f"/api/v1/documents/{document_id}/versions",
        files={
            "file": (
                "unparsed.docx",
                _build_docx_bytes(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        data={"version_label": "v1.0"},
        headers=auth_headers,
    )
    version_id = version_response.json()["data"]["id"]

    response = client.post(
        f"/api/v1/document-versions/{version_id}/requirement-candidates/generate",
        json={"force_regenerate": False},
        headers=auth_headers,
    )

    assert response.status_code == 409
    assert response.json()["detail"] == "Document version must be parsed before extracting requirements"


def test_reject_accepted_candidate_returns_conflict(client, auth_headers, monkeypatch):
    from app.services import requirement_candidates as candidate_service

    monkeypatch.setattr(candidate_service, "get_llm_adapter", lambda: FakeRequirementExtractionAdapter())
    _, _, version_id = _create_parsed_version(client, auth_headers)

    generate_response = client.post(
        f"/api/v1/document-versions/{version_id}/requirement-candidates/generate",
        json={"force_regenerate": False},
        headers=auth_headers,
    )
    candidate_id = generate_response.json()["data"]["candidates"][0]["id"]

    # Accept first
    accept_response = client.post(
        f"/api/v1/requirement-candidates/{candidate_id}/accept",
        headers=auth_headers,
    )
    assert accept_response.status_code == 200
    assert accept_response.json()["data"]["status"] == "accepted"

    # Reject the already-accepted candidate should fail
    reject_response = client.post(
        f"/api/v1/requirement-candidates/{candidate_id}/reject",
        json={"reason": "Changed my mind"},
        headers=auth_headers,
    )
    assert reject_response.status_code == 409


def test_force_regenerate_preserves_existing_pending_candidates_on_llm_failure(
    client,
    auth_headers,
    monkeypatch,
):
    from app.services import requirement_candidates as candidate_service

    monkeypatch.setattr(candidate_service, "get_llm_adapter", lambda: FakeRequirementExtractionAdapter())
    _, _, version_id = _create_parsed_version(client, auth_headers)

    initial_response = client.post(
        f"/api/v1/document-versions/{version_id}/requirement-candidates/generate",
        json={"force_regenerate": False},
        headers=auth_headers,
    )
    assert initial_response.status_code == 200
    assert [c["requirement_code"] for c in initial_response.json()["data"]["candidates"]] == [
        "REQ-AUTH-001",
        "REQ-AUDIT-002",
    ]

    class FailingRequirementExtractionAdapter:
        def generate_requirement_candidates(self, payload):
            return FakeExtractionResult(
                candidates=[],
                provider_used="gemini",
                fallback_used=True,
                error_message="provider unavailable",
            )

    monkeypatch.setattr(candidate_service, "get_llm_adapter", lambda: FailingRequirementExtractionAdapter())

    regen_response = client.post(
        f"/api/v1/document-versions/{version_id}/requirement-candidates/generate",
        json={"force_regenerate": True},
        headers=auth_headers,
    )
    assert regen_response.status_code == 200
    regen_payload = regen_response.json()["data"]
    assert regen_payload["error_message"] == "provider unavailable"
    assert [c["requirement_code"] for c in regen_payload["candidates"]] == [
        "REQ-AUTH-001",
        "REQ-AUDIT-002",
    ]

    list_response = client.get(
        f"/api/v1/document-versions/{version_id}/requirement-candidates",
        headers=auth_headers,
    )
    assert list_response.status_code == 200
    assert [c["requirement_code"] for c in list_response.json()["data"]["candidates"]] == [
        "REQ-AUTH-001",
        "REQ-AUDIT-002",
    ]


def test_generate_requirement_candidates_enforces_rate_limit(
    client,
    auth_headers,
    register_user,
    monkeypatch,
):
    from app.core.config import settings
    from app.services import requirement_candidates as candidate_service

    monkeypatch.setattr(candidate_service, "get_llm_adapter", lambda: FakeRequirementExtractionAdapter())
    monkeypatch.setattr(settings, "ai_summary_rate_limit_max_attempts", 2, raising=False)
    monkeypatch.setattr(settings, "ai_rate_limit_window_seconds", 60, raising=False)

    _, _, version_id = _create_parsed_version(client, auth_headers)

    outsider = register_user(email="outsider-req@example.com")
    for _ in range(4):
        forbidden_resp = client.post(
            f"/api/v1/document-versions/{version_id}/requirement-candidates/generate",
            json={"force_regenerate": False},
            headers=outsider["headers"],
        )
        assert forbidden_resp.status_code == 404

    first = client.post(
        f"/api/v1/document-versions/{version_id}/requirement-candidates/generate",
        json={"force_regenerate": False},
        headers=auth_headers,
    )
    assert first.status_code == 200

    second = client.post(
        f"/api/v1/document-versions/{version_id}/requirement-candidates/generate",
        json={"force_regenerate": False},
        headers=auth_headers,
    )
    assert second.status_code == 200

    limited = client.post(
        f"/api/v1/document-versions/{version_id}/requirement-candidates/generate",
        json={"force_regenerate": False},
        headers=auth_headers,
    )
    assert limited.status_code == 429
    assert "Retry-After" in limited.headers


def test_generate_requirement_candidates_bounds_blocks_and_truncates_source_section(
    client,
    auth_headers,
    session_factory,
    monkeypatch,
):
    from app.models import DocumentBlock, DocumentVersion
    from app.services import requirement_candidates as candidate_service

    _, _, version_id = _create_parsed_version(client, auth_headers)

    with session_factory() as session:
        from sqlalchemy import select

        version = session.get(DocumentVersion, version_id)
        assert version is not None and version.active_parse_run_id is not None
        first_block = session.scalar(
            select(DocumentBlock)
            .where(DocumentBlock.parse_run_id == version.active_parse_run_id)
            .order_by(DocumentBlock.order_index)
        )
        assert first_block is not None
        for idx in range(10):
            session.add(
                DocumentBlock(
                    document_version_id=version.id,
                    parse_run_id=version.active_parse_run_id,
                    surface_id=first_block.surface_id,
                    block_key=f"extra-block-{idx}",
                    block_type="paragraph",
                    section_title="Long Section",
                    raw_content="X" * 8000,
                    normalized_content="X" * 8000,
                    order_index=100 + idx,
                    surface_order_index=100 + idx,
                )
            )
        session.commit()

    captured_payload: dict[str, object] = {}

    class BoundedCheckAdapter:
        def generate_requirement_candidates(self, payload):
            captured_payload.update(payload)
            return FakeExtractionResult(
                candidates=[
                    FakeExtractionCandidate(
                        requirement_code="REQ-BOUND-001",
                        title="Bounded Requirement",
                        description="Checks truncation and budget.",
                        source_section="S" * 400,
                        source_block_key="body-main-block-0001",
                        confidence=0.9,
                    )
                ],
                provider_used="fake",
                fallback_used=False,
                error_message=None,
            )

    monkeypatch.setattr(candidate_service, "get_llm_adapter", lambda: BoundedCheckAdapter())

    response = client.post(
        f"/api/v1/document-versions/{version_id}/requirement-candidates/generate",
        json={"force_regenerate": False},
        headers=auth_headers,
    )
    assert response.status_code == 200
    candidates = response.json()["data"]["candidates"]
    assert len(candidates) == 1
    assert len(candidates[0]["source_section"]) == 255

    blocks = captured_payload["blocks"]
    total_chars = sum(len(block["content"]) for block in blocks)
    assert total_chars <= candidate_service.MAX_EXTRACTION_BLOCK_CHARS
    assert len(blocks) < 13


def test_generate_requirement_candidates_batches_existing_lookup_query_count(
    client,
    auth_headers,
    session_factory,
    monkeypatch,
):
    from sqlalchemy import event

    from app.models import DocumentVersion
    from app.services import requirement_candidates as candidate_service

    _, _, version_id = _create_parsed_version(client, auth_headers)

    class ManyCandidatesAdapter:
        def generate_requirement_candidates(self, payload):
            return FakeExtractionResult(
                candidates=[
                    FakeExtractionCandidate(
                        requirement_code=f"REQ-BATCH-{idx:03d}",
                        title=f"Requirement {idx}",
                        description=f"Requirement description {idx}",
                        source_section="Functional Requirements",
                        source_block_key=f"body-main-block-{idx:04d}",
                        confidence=0.9,
                    )
                    for idx in range(10)
                ],
                provider_used="fake",
                fallback_used=False,
                error_message=None,
            )

    monkeypatch.setattr(candidate_service, "get_llm_adapter", lambda: ManyCandidatesAdapter())

    queries: list[str] = []
    engine = session_factory.kw["bind"]

    def _before_cursor_execute(conn, cursor, statement, parameters, context, executemany):
        queries.append(statement)

    with session_factory() as session:
        version = session.get(DocumentVersion, version_id)
        assert version is not None
        event.listen(engine, "before_cursor_execute", _before_cursor_execute)
        try:
            result = candidate_service.generate_requirement_candidates(session, version)
        finally:
            event.remove(engine, "before_cursor_execute", _before_cursor_execute)

    select_queries = [q for q in queries if q.lstrip().upper().startswith("SELECT")]
    assert len(result["candidates"]) == 10
    assert len(select_queries) <= 5


