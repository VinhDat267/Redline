from contextlib import contextmanager
from io import BytesIO
import json

import httpx
import pytest
from docx import Document as DocxDocument
from sqlalchemy import event, select
from sqlalchemy.dialects import postgresql

from app.core.config import settings
from app.core.vector_config import EMBEDDING_DIMENSIONS
from app.models import (
    Document,
    DocumentBlock,
    DocumentParseRun,
    DocumentSurface,
    DocumentVersion,
    Project,
)
from app.services import document_parser, rag_service


def _build_docx(paragraphs: list[tuple[str, str | None]]) -> bytes:
    document = DocxDocument()
    for text, style in paragraphs:
        paragraph = document.add_paragraph(text)
        if style is not None:
            paragraph.style = style

    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def test_parse_generates_embeddings_for_document_blocks(client, auth_headers, session_factory):
    project_response = client.post(
        "/api/v1/projects",
        json={"name": "RAG Project", "description": "Embedding baseline"},
        headers=auth_headers,
    )
    project_id = project_response.json()["data"]["id"]

    document_response = client.post(
        f"/api/v1/projects/{project_id}/documents",
        json={
            "title": "Embedding Spec",
            "document_type": "SPEC",
            "description": "Embedding target",
        },
        headers=auth_headers,
    )
    document_id = document_response.json()["data"]["id"]

    version_response = client.post(
        f"/api/v1/documents/{document_id}/versions",
        files={
            "file": (
                "embedding.docx",
                _build_docx(
                    [
                        ("Liability", "Heading 1"),
                        ("The liability cap is limited to $500,000.", None),
                    ]
                ),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        data={"version_label": "v1.0"},
        headers=auth_headers,
    )
    version_id = version_response.json()["data"]["id"]

    parse_response = client.post(f"/api/v1/document-versions/{version_id}/parse", headers=auth_headers)
    assert parse_response.status_code == 200

    with session_factory() as session:
        uses_postgres = rag_service._session_uses_postgres(session)
        blocks = list(
            session.scalars(
                select(DocumentBlock)
                .where(DocumentBlock.document_version_id == version_id)
                .order_by(DocumentBlock.order_index)
            )
        )

    assert blocks
    if uses_postgres:
        assert all(block.embedding_vector_json is None for block in blocks)
    else:
        assert all(block.embedding_vector_json for block in blocks)
    assert all(block.embedding_vector for block in blocks)
    assert all(block.embedding_provider for block in blocks)


def test_retrieval_rejects_failed_reparse_with_previous_active_parse(
    client,
    auth_headers,
    session_factory,
):
    project_response = client.post(
        "/api/v1/projects",
        json={"name": "RAG Failed Draft", "description": "Failed reparse guard"},
        headers=auth_headers,
    )
    project_id = project_response.json()["data"]["id"]

    document_response = client.post(
        f"/api/v1/projects/{project_id}/documents",
        json={
            "title": "Failed Draft Contract",
            "document_type": "CONTRACT",
            "description": "Draft should not feed retrieval after failed reparse",
        },
        headers=auth_headers,
    )
    document_id = document_response.json()["data"]["id"]

    version_response = client.post(
        f"/api/v1/documents/{document_id}/versions",
        files={
            "file": (
                "failed-draft.docx",
                _build_docx(
                    [
                        ("Liability", "Heading 1"),
                        ("The liability cap is limited to $500,000.", None),
                    ]
                ),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        data={"version_label": "v1.0"},
        headers=auth_headers,
    )
    version_id = version_response.json()["data"]["id"]

    parse_response = client.post(f"/api/v1/document-versions/{version_id}/parse", headers=auth_headers)
    assert parse_response.status_code == 200

    with session_factory() as session:
        version = session.get(DocumentVersion, version_id)
        assert version.active_parse_run_id is not None
        version.parse_status = "failed"
        session.add(version)
        session.commit()

        try:
            rag_service.retrieve_similar_blocks(
                session,
                document_id=document_id,
                draft_id=version_id,
                query="What is the liability cap?",
                limit=2,
            )
        except ValueError as exc:
            assert str(exc) == "Contract draft must be parsed successfully before retrieval"
        else:
            raise AssertionError("failed draft should not be used for retrieval")


def test_openai_compatible_embedding_provider_returns_configured_vector(monkeypatch):
    captured_request = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured_request["url"] = str(request.url)
        captured_request["authorization"] = request.headers.get("authorization")
        captured_request["payload"] = request.read().decode("utf-8")
        return httpx.Response(
            200,
            json={
                "object": "list",
                "data": [
                    {
                        "object": "embedding",
                        "index": 0,
                        "embedding": [0.001] * 3072,
                    }
                ],
                "model": "gemini/gemini-embedding-2-preview",
            },
        )

    monkeypatch.setattr(settings, "rag_embedding_provider", "openai_compatible")
    monkeypatch.setattr(settings, "rag_embedding_base_url", "http://embedding.test/v1")
    monkeypatch.setattr(settings, "rag_embedding_api_key", "embedding-key")
    monkeypatch.setattr(settings, "rag_embedding_model", "gemini/gemini-embedding-2-preview")
    monkeypatch.setattr(settings, "rag_embedding_dimensions", 3072)
    monkeypatch.setattr(settings, "rag_embedding_fallback_to_local_hash", False)
    monkeypatch.setattr(
        rag_service,
        "_embedding_client_factory",
        lambda timeout: httpx.Client(transport=httpx.MockTransport(handler), timeout=timeout),
    )

    provider, vector, vector_json = rag_service.build_block_embedding_payload_from_text(
        block_type="paragraph",
        section_title="Liability",
        content="The liability cap is limited to $500,000.",
    )

    assert provider == "openai-compatible:gemini/gemini-embedding-2-preview"
    assert len(vector) == 3072
    assert rag_service.deserialize_embedding(vector_json) == vector
    assert captured_request["url"] == "http://embedding.test/v1/embeddings"
    assert captured_request["authorization"] == "Bearer embedding-key"
    assert "gemini/gemini-embedding-2-preview" in captured_request["payload"]


def test_gemini_openai_compatible_embeddings_reuse_gemini_api_key(monkeypatch):
    captured_request = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured_request["url"] = str(request.url)
        captured_request["authorization"] = request.headers.get("authorization")
        captured_request["payload"] = request.read().decode("utf-8")
        return httpx.Response(
            200,
            json={
                "object": "list",
                "data": [
                    {
                        "object": "embedding",
                        "index": 0,
                        "embedding": [0.002] * 3072,
                    }
                ],
                "model": "gemini-embedding-2",
            },
        )

    monkeypatch.setattr(settings, "ai_gemini_api_key", "gemini-key")
    monkeypatch.setattr(settings, "ai_openai_api_key", None)
    monkeypatch.setattr(settings, "rag_embedding_provider", "openai_compatible")
    monkeypatch.setattr(
        settings,
        "rag_embedding_base_url",
        "https://generativelanguage.googleapis.com/v1beta/openai",
    )
    monkeypatch.setattr(settings, "rag_embedding_api_key", None)
    monkeypatch.setattr(settings, "rag_embedding_model", "gemini-embedding-2")
    monkeypatch.setattr(settings, "rag_embedding_dimensions", 3072)
    monkeypatch.setattr(settings, "rag_embedding_fallback_to_local_hash", False)
    monkeypatch.setattr(
        rag_service,
        "_embedding_client_factory",
        lambda timeout: httpx.Client(transport=httpx.MockTransport(handler), timeout=timeout),
    )

    provider, vector, _vector_json = rag_service.build_text_embedding_payload("Redline RAG health check.")

    assert provider == "openai-compatible:gemini-embedding-2"
    assert vector == [0.002] * 3072
    assert captured_request["url"] == "https://generativelanguage.googleapis.com/v1beta/openai/embeddings"
    assert captured_request["authorization"] == "Bearer gemini-key"
    assert '"model":"gemini-embedding-2"' in captured_request["payload"]


def test_parse_batches_openai_compatible_embeddings_for_document_blocks(
    monkeypatch,
    client,
    auth_headers,
    session_factory,
):
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.read().decode("utf-8"))
        requests.append(payload)
        inputs = payload["input"]
        assert isinstance(inputs, list)
        return httpx.Response(
            200,
            json={
                "object": "list",
                "data": [
                    {
                        "object": "embedding",
                        "index": index,
                        "embedding": [0.01 + index] * 3072,
                    }
                    for index, _text in enumerate(inputs)
                ],
                "model": "gemini/gemini-embedding-2-preview",
            },
        )

    monkeypatch.setattr(settings, "rag_embedding_provider", "openai_compatible")
    monkeypatch.setattr(settings, "rag_embedding_base_url", "http://embedding.test/v1")
    monkeypatch.setattr(settings, "rag_embedding_api_key", "embedding-key")
    monkeypatch.setattr(settings, "rag_embedding_model", "gemini/gemini-embedding-2-preview")
    monkeypatch.setattr(settings, "rag_embedding_dimensions", 3072)
    monkeypatch.setattr(settings, "rag_embedding_fallback_to_local_hash", False)
    monkeypatch.setattr(
        rag_service,
        "_embedding_client_factory",
        lambda timeout: httpx.Client(transport=httpx.MockTransport(handler), timeout=timeout),
    )

    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Batched RAG Project", "description": "Embedding latency baseline"},
        headers=auth_headers,
    )
    project_id = project_response.json()["data"]["id"]

    document_response = client.post(
        f"/api/v1/projects/{project_id}/documents",
        json={
            "title": "Batched Embedding Spec",
            "document_type": "SPEC",
            "description": "Embedding target",
        },
        headers=auth_headers,
    )
    document_id = document_response.json()["data"]["id"]

    version_response = client.post(
        f"/api/v1/documents/{document_id}/versions",
        files={
            "file": (
                "batched-embedding.docx",
                _build_docx(
                    [
                        ("Liability", "Heading 1"),
                        ("The liability cap is limited to $500,000.", None),
                        ("Term", "Heading 1"),
                        ("The agreement renews after twelve months.", None),
                    ]
                ),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        data={"version_label": "v1.0"},
        headers=auth_headers,
    )
    version_id = version_response.json()["data"]["id"]

    parse_response = client.post(f"/api/v1/document-versions/{version_id}/parse", headers=auth_headers)
    assert parse_response.status_code == 200

    with session_factory() as session:
        blocks = list(
            session.scalars(
                select(DocumentBlock)
                .where(DocumentBlock.document_version_id == version_id)
                .order_by(DocumentBlock.order_index)
            )
        )

    assert len(blocks) == 4
    assert len(requests) == 1
    assert len(requests[0]["input"]) == len(blocks)
    assert [block.embedding_provider for block in blocks] == [
        "openai-compatible:gemini/gemini-embedding-2-preview"
    ] * len(blocks)
    assert blocks[0].embedding_vector == pytest.approx([0.01] * 3072, abs=1e-3)
    assert blocks[3].embedding_vector == pytest.approx([3.01] * 3072, abs=1e-2)


def test_embedding_provider_falls_back_to_local_hash_when_configured(monkeypatch):
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": {"message": "provider unavailable"}})

    monkeypatch.setattr(settings, "rag_embedding_provider", "openai_compatible")
    monkeypatch.setattr(settings, "rag_embedding_base_url", "http://embedding.test/v1")
    monkeypatch.setattr(settings, "rag_embedding_api_key", "embedding-key")
    monkeypatch.setattr(settings, "rag_embedding_model", "gemini/gemini-embedding-2-preview")
    monkeypatch.setattr(settings, "rag_embedding_dimensions", 3072)
    monkeypatch.setattr(settings, "rag_embedding_fallback_to_local_hash", True)
    monkeypatch.setattr(
        rag_service,
        "_embedding_client_factory",
        lambda timeout: httpx.Client(transport=httpx.MockTransport(handler), timeout=timeout),
    )

    provider, vector, vector_json = rag_service.build_block_embedding_payload_from_text(
        block_type="paragraph",
        section_title="Liability",
        content="The liability cap is limited to $500,000.",
    )

    assert provider == "local-hash"
    assert len(vector) == 3072
    assert rag_service.deserialize_embedding(vector_json) == vector


def test_retrieval_falls_back_ephemerally_without_overwriting_remote_embeddings(
    monkeypatch,
    client,
    auth_headers,
    session_factory,
):
    provider_available = {"value": True}

    def handler(request: httpx.Request) -> httpx.Response:
        if not provider_available["value"]:
            return httpx.Response(500, json={"error": {"message": "provider unavailable"}})

        payload = json.loads(request.read().decode("utf-8"))
        inputs = payload["input"]
        assert isinstance(inputs, list)
        return httpx.Response(
            200,
            json={
                "object": "list",
                "data": [
                    {
                        "object": "embedding",
                        "index": index,
                        "embedding": [0.01 + index] * 3072,
                    }
                    for index, _text in enumerate(inputs)
                ],
                "model": "gemini/gemini-embedding-2-preview",
            },
        )

    monkeypatch.setattr(settings, "rag_embedding_provider", "openai_compatible")
    monkeypatch.setattr(settings, "rag_embedding_base_url", "http://embedding.test/v1")
    monkeypatch.setattr(settings, "rag_embedding_api_key", "embedding-key")
    monkeypatch.setattr(settings, "rag_embedding_model", "gemini/gemini-embedding-2-preview")
    monkeypatch.setattr(settings, "rag_embedding_dimensions", 3072)
    monkeypatch.setattr(settings, "rag_embedding_fallback_to_local_hash", True)
    monkeypatch.setattr(
        rag_service,
        "_embedding_client_factory",
        lambda timeout: httpx.Client(transport=httpx.MockTransport(handler), timeout=timeout),
    )

    project_response = client.post(
        "/api/v1/projects",
        json={"name": "Fallback Retrieval", "description": "Provider mismatch regression"},
        headers=auth_headers,
    )
    project_id = project_response.json()["data"]["id"]

    document_response = client.post(
        f"/api/v1/projects/{project_id}/documents",
        json={
            "title": "Fallback Retrieval Spec",
            "document_type": "CONTRACT",
            "description": "Embedding provider mismatch target",
        },
        headers=auth_headers,
    )
    document_id = document_response.json()["data"]["id"]

    version_response = client.post(
        f"/api/v1/documents/{document_id}/versions",
        files={
            "file": (
                "fallback-retrieval.docx",
                _build_docx(
                    [
                        ("Liability", "Heading 1"),
                        ("The liability cap is limited to $500,000.", None),
                    ]
                ),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        data={"version_label": "v1.0"},
        headers=auth_headers,
    )
    version_id = version_response.json()["data"]["id"]
    parse_response = client.post(f"/api/v1/document-versions/{version_id}/parse", headers=auth_headers)
    assert parse_response.status_code == 200

    with session_factory() as session:
        provider_backed_blocks = list(
            session.scalars(
                select(DocumentBlock)
                .where(DocumentBlock.document_version_id == version_id)
                .order_by(DocumentBlock.order_index)
            )
        )
        assert provider_backed_blocks
        assert {block.embedding_provider for block in provider_backed_blocks} == {
            "openai-compatible:gemini/gemini-embedding-2-preview"
        }
        original_vectors = {block.id: block.embedding_vector for block in provider_backed_blocks}

        provider_available["value"] = False
        results = rag_service.retrieve_similar_blocks(
            session,
            document_id=document_id,
            query="What is the liability cap?",
            limit=2,
        )

        refreshed_blocks = list(
            session.scalars(
                select(DocumentBlock)
                .where(DocumentBlock.document_version_id == version_id)
                .order_by(DocumentBlock.order_index)
            )
        )

    assert results
    assert any("liability cap" in result["content"].lower() for result in results)
    assert {block.embedding_provider for block in refreshed_blocks} == {
        "openai-compatible:gemini/gemini-embedding-2-preview"
    }
    assert {block.id: block.embedding_vector for block in refreshed_blocks} == original_vectors


def _seed_contract_blocks(
    session,
    *,
    contents: list[tuple[str | None, str]],
    embedding_provider: str | None,
    embedding_vector: list[float] | None,
    embedding_vector_json: str | None,
) -> tuple[int, int, int, list[int]]:
    project = Project(name="Seeded RAG Project", description="Seeded RAG contract")
    session.add(project)
    session.flush()

    document = Document(project_id=project.id, title="Seeded Contract", document_type="CONTRACT")
    session.add(document)
    session.flush()

    version = DocumentVersion(
        document_id=document.id,
        version_label="v1.0",
        file_name="seeded.docx",
        file_path="uploads/seeded.docx",
        parse_status="parsed",
    )
    session.add(version)
    session.flush()

    parse_run = DocumentParseRun(
        document_version_id=version.id,
        parser_version="test",
        status="completed",
    )
    session.add(parse_run)
    session.flush()
    version.active_parse_run_id = parse_run.id

    surface = DocumentSurface(
        parse_run_id=parse_run.id,
        surface_type="body",
        surface_key="body",
        logical_order_index=0,
    )
    session.add(surface)
    session.flush()

    block_ids: list[int] = []
    for index, (section_title, content) in enumerate(contents, start=1):
        block = DocumentBlock(
            document_version_id=version.id,
            parse_run_id=parse_run.id,
            surface_id=surface.id,
            block_key=f"body-{index:04d}",
            block_type="paragraph",
            section_title=section_title,
            heading_level=None,
            order_index=index,
            surface_order_index=index,
            raw_content=content,
            normalized_content=content,
            embedding_provider=embedding_provider,
            embedding_vector=embedding_vector,
            embedding_vector_json=embedding_vector_json,
        )
        session.add(block)
        session.flush()
        block_ids.append(block.id)

    session.commit()
    return document.id, version.id, parse_run.id, block_ids


@contextmanager
def _capture_sql(session):
    executed_sql: list[str] = []
    bind = session.get_bind()

    def _listener(_conn, _cur, stmt, _params, _ctx, _em):
        executed_sql.append(stmt)

    event.listen(bind, "before_cursor_execute", _listener)
    try:
        yield executed_sql
    finally:
        event.remove(bind, "before_cursor_execute", _listener)


def test_transient_embedding_outage_fallback_does_not_overwrite_stored_remote_embeddings(
    monkeypatch,
    session_factory,
):
    remote_vector = [0.25] * EMBEDDING_DIMENSIONS
    remote_json = rag_service.serialize_embedding(remote_vector)

    with session_factory() as session:
        document_id, version_id, _parse_run_id, _block_ids = _seed_contract_blocks(
            session,
            contents=[
                ("Liability", "The liability cap is limited to $500,000."),
                ("Governing Law", "This agreement is governed by Delaware law."),
            ],
            embedding_provider="openai-compatible:gemini-embedding-2",
            embedding_vector=remote_vector,
            embedding_vector_json=remote_json,
        )

    monkeypatch.setattr(settings, "rag_embedding_provider", "openai_compatible")
    monkeypatch.setattr(settings, "rag_embedding_base_url", "http://embedding.test/v1")
    monkeypatch.setattr(settings, "rag_embedding_api_key", "embedding-key")
    monkeypatch.setattr(settings, "rag_embedding_model", "gemini-embedding-2")
    monkeypatch.setattr(settings, "rag_embedding_fallback_to_local_hash", True)
    monkeypatch.setattr(
        rag_service,
        "_embedding_client_factory",
        lambda timeout: httpx.Client(
            transport=httpx.MockTransport(
                lambda _req: httpx.Response(503, json={"error": "transient outage"})
            ),
            timeout=timeout,
        ),
    )

    with session_factory() as session:
        with _capture_sql(session) as executed_sql:
            results = rag_service.retrieve_similar_blocks(
                session,
                document_id=document_id,
                draft_id=version_id,
                query="What is the liability cap?",
                limit=2,
            )
            session.commit()

    with session_factory() as session:
        blocks = list(
            session.scalars(
                select(DocumentBlock)
                .where(DocumentBlock.document_version_id == version_id)
                .order_by(DocumentBlock.order_index)
            )
        )

    assert results
    assert "liability cap" in str(results[0]["content"]).lower()
    assert [block.embedding_provider for block in blocks] == [
        "openai-compatible:gemini-embedding-2",
        "openai-compatible:gemini-embedding-2",
    ]
    assert all(block.embedding_vector == remote_vector for block in blocks)
    assert all(block.embedding_vector_json == remote_json for block in blocks)
    block_selects = [sql for sql in executed_sql if "FROM document_blocks" in sql]
    assert block_selects
    assert all("embedding_vector_json" not in sql for sql in block_selects)
    assert all("document_blocks.embedding_vector " not in sql for sql in block_selects)


def test_ensure_block_embeddings_batches_missing_blocks_instead_of_n_plus_1(
    monkeypatch,
    session_factory,
):
    with session_factory() as session:
        _doc_id, version_id, _parse_run_id, _block_ids = _seed_contract_blocks(
            session,
            contents=[(f"Clause {idx}", f"Contract clause number {idx}.") for idx in range(1, 11)],
            embedding_provider=None,
            embedding_vector=None,
            embedding_vector_json=None,
        )

    calls: list[list[str]] = []
    original_build_payloads = rag_service.build_text_embedding_payloads

    def spy_build_payloads(texts: list[str]):
        calls.append(list(texts))
        return original_build_payloads(texts)

    monkeypatch.setattr(rag_service, "build_text_embedding_payloads", spy_build_payloads)

    with session_factory() as session:
        blocks = list(
            session.scalars(
                select(DocumentBlock)
                .where(DocumentBlock.document_version_id == version_id)
                .order_by(DocumentBlock.order_index)
            )
        )
        rag_service._ensure_block_embeddings(
            session,
            blocks,
            embedding_provider="local-hash",
        )
        session.commit()

    assert len(calls) == 1
    assert len(calls[0]) == 10

    with session_factory() as session:
        uses_postgres = rag_service._session_uses_postgres(session)
        refreshed = list(
            session.scalars(
                select(DocumentBlock)
                .where(DocumentBlock.document_version_id == version_id)
                .order_by(DocumentBlock.order_index)
            )
        )
    assert all(block.embedding_provider == "local-hash" for block in refreshed)
    assert all(block.embedding_vector is not None for block in refreshed)
    if uses_postgres:
        assert all(block.embedding_vector_json is None for block in refreshed)
    else:
        assert all(block.embedding_vector_json is not None for block in refreshed)


def test_ensure_block_embeddings_chunks_and_checks_cancellation_between_batches(
    monkeypatch,
    session_factory,
):
    monkeypatch.setattr(settings, "rag_embedding_batch_size", 4)
    with session_factory() as session:
        _doc_id, version_id, _parse_run_id, _block_ids = _seed_contract_blocks(
            session,
            contents=[(f"Clause {idx}", f"Clause body {idx}.") for idx in range(1, 10)],
            embedding_provider=None,
            embedding_vector=None,
            embedding_vector_json=None,
        )

    batch_sizes: list[int] = []
    original_build_payloads = rag_service.build_text_embedding_payloads

    def spy_build_payloads(texts: list[str]):
        batch_sizes.append(len(texts))
        return original_build_payloads(texts)

    monkeypatch.setattr(rag_service, "build_text_embedding_payloads", spy_build_payloads)

    cancel_checks = {"count": 0}

    def cancel_on_second_batch() -> bool:
        cancel_checks["count"] += 1
        return cancel_checks["count"] >= 2

    with session_factory() as session:
        blocks = list(
            session.scalars(
                select(DocumentBlock)
                .where(DocumentBlock.document_version_id == version_id)
                .order_by(DocumentBlock.order_index)
            )
        )
        with pytest.raises(rag_service.RetrievalCancelled):
            rag_service._ensure_block_embeddings(
                session,
                blocks,
                embedding_provider="local-hash",
                should_cancel=cancel_on_second_batch,
            )

    assert batch_sizes == [4]


def test_ensure_block_embeddings_never_overwrites_remote_with_local_hash_fallback(
    monkeypatch,
    session_factory,
):
    remote_vector = [0.5] * EMBEDDING_DIMENSIONS
    remote_json = rag_service.serialize_embedding(remote_vector)

    with session_factory() as session:
        _doc_id, version_id, _parse_run_id, _block_ids = _seed_contract_blocks(
            session,
            contents=[("Liability", "Existing remote clause.")],
            embedding_provider="openai-compatible:gemini-embedding-2",
            embedding_vector=remote_vector,
            embedding_vector_json=remote_json,
        )

    monkeypatch.setattr(settings, "rag_embedding_provider", "openai_compatible")
    monkeypatch.setattr(settings, "rag_embedding_base_url", "http://embedding.test/v1")
    monkeypatch.setattr(settings, "rag_embedding_api_key", "embedding-key")
    monkeypatch.setattr(settings, "rag_embedding_model", "gemini-embedding-2")
    monkeypatch.setattr(settings, "rag_embedding_fallback_to_local_hash", True)
    monkeypatch.setattr(
        rag_service,
        "_embedding_client_factory",
        lambda timeout: httpx.Client(
            transport=httpx.MockTransport(
                lambda _req: httpx.Response(500, json={"error": "outage"})
            ),
            timeout=timeout,
        ),
    )

    with session_factory() as session:
        blocks = list(
            session.scalars(
                select(DocumentBlock).where(DocumentBlock.document_version_id == version_id)
            )
        )
        rag_service._ensure_block_embeddings(
            session,
            blocks,
            embedding_provider="local-hash",
        )
        rag_service._ensure_block_embeddings(
            session,
            blocks,
            embedding_provider="openai-compatible:gemini-embedding-2",
        )
        session.commit()

    with session_factory() as session:
        stored = session.scalar(
            select(DocumentBlock).where(DocumentBlock.document_version_id == version_id)
        )
    assert stored is not None
    assert stored.embedding_provider == "openai-compatible:gemini-embedding-2"
    assert stored.embedding_vector == remote_vector
    assert stored.embedding_vector_json == remote_json


def test_cosine_similarity_normalizes_unnormalized_vectors():
    assert rag_service.cosine_similarity([2.0, 0.0], [3.0, 0.0]) == pytest.approx(1.0)
    assert rag_service.cosine_similarity([0.0, 0.0], [3.0, 0.0]) == 0.0


def test_postgres_retrieve_similar_blocks_compiles_halfvec_distance_filter():
    captured_queries = []

    class FakeResult:
        def all(self):
            return []

    class FakePostgresSession:
        def execute(self, statement):
            captured_queries.append(statement)
            return FakeResult()

    results = rag_service._retrieve_similar_blocks_postgres(
        FakePostgresSession(),
        parse_run_id=42,
        embedding_provider="openai-compatible:gemini-embedding-2",
        query_embedding=[0.1] * EMBEDDING_DIMENSIONS,
        limit=5,
        exclude_block_ids={99},
    )

    assert results == []
    assert len(captured_queries) == 1
    compiled = str(captured_queries[0].compile(dialect=postgresql.dialect()))
    select_part, where_part = compiled.split("FROM document_blocks", maxsplit=1)
    assert "<=>" in compiled
    assert "document_blocks.embedding_vector <=>" in select_part
    assert "embedding_vector_json" not in select_part
    assert "< %(" in where_part
    assert "NOT IN" in where_part


def test_postgres_retrieve_similar_blocks_uses_lightweight_id_check_and_skips_json(
    monkeypatch,
    session_factory,
):
    remote_vector = [0.2] * EMBEDDING_DIMENSIONS
    with session_factory() as session:
        document_id, version_id, parse_run_id, block_ids = _seed_contract_blocks(
            session,
            contents=[
                ("Liability", "Existing postgres block without json."),
                ("Term", "Second postgres block needing embedding."),
            ],
            embedding_provider="openai-compatible:gemini-embedding-2",
            embedding_vector=remote_vector,
            embedding_vector_json=None,
        )
        second_block = session.get(DocumentBlock, block_ids[1])
        second_block.embedding_vector = None
        second_block.embedding_provider = None
        session.commit()

    monkeypatch.setattr(settings, "rag_embedding_provider", "openai_compatible")
    monkeypatch.setattr(settings, "rag_embedding_base_url", "http://embedding.test/v1")
    monkeypatch.setattr(settings, "rag_embedding_api_key", "embedding-key")
    monkeypatch.setattr(settings, "rag_embedding_model", "gemini-embedding-2")
    monkeypatch.setattr(rag_service, "_session_uses_postgres", lambda _session: True)

    embedded_batches: list[list[str]] = []

    def fake_payloads(texts: list[str]):
        embedded_batches.append(list(texts))
        return [
            (
                "openai-compatible:gemini-embedding-2",
                [0.4] * EMBEDDING_DIMENSIONS,
                rag_service.serialize_embedding([0.4] * EMBEDDING_DIMENSIONS),
            )
            for _ in texts
        ]

    monkeypatch.setattr(rag_service, "build_text_embedding_payloads", fake_payloads)

    postgres_calls = []

    def fake_pg_retrieve(
        _session,
        *,
        parse_run_id: int,
        embedding_provider: str,
        query_embedding: list[float],
        limit: int,
        exclude_block_ids: set[int],
    ):
        postgres_calls.append((parse_run_id, embedding_provider, limit, exclude_block_ids))
        return [{"block_id": block_ids[0], "content": "ok", "score": 0.9}]

    monkeypatch.setattr(rag_service, "_retrieve_similar_blocks_postgres", fake_pg_retrieve)

    with session_factory() as session:
        with _capture_sql(session) as first_call_sql:
            results = rag_service.retrieve_similar_blocks(
                session,
                document_id=document_id,
                draft_id=version_id,
                query="liability",
                limit=3,
                query_embedding_payload=("openai-compatible:gemini-embedding-2", remote_vector),
            )
            session.commit()

    first_block_selects = [sql for sql in first_call_sql if "FROM document_blocks" in sql]
    assert len(first_block_selects) == 2
    assert "SELECT document_blocks.id" in first_block_selects[0]
    assert "embedding_vector_json" not in first_block_selects[1]
    assert "document_blocks.embedding_vector " not in first_block_selects[1]

    assert results == [{"block_id": block_ids[0], "content": "ok", "score": 0.9}]
    assert len(embedded_batches) == 1
    assert len(embedded_batches[0]) == 1
    assert "Second postgres block" in embedded_batches[0][0]
    assert postgres_calls == [(parse_run_id, "openai-compatible:gemini-embedding-2", 3, set())]

    with session_factory() as session:
        updated_second = session.get(DocumentBlock, block_ids[1])
        assert updated_second is not None
        assert updated_second.embedding_provider == "openai-compatible:gemini-embedding-2"
        assert updated_second.embedding_vector == pytest.approx([0.4] * EMBEDDING_DIMENSIONS, abs=1e-3)
        assert updated_second.embedding_vector_json is None

    with session_factory() as session:
        with _capture_sql(session) as executed_sql:
            rag_service.retrieve_similar_blocks(
                session,
                document_id=document_id,
                draft_id=version_id,
                query="liability",
                limit=3,
                query_embedding_payload=("openai-compatible:gemini-embedding-2", remote_vector),
            )

    block_selects = [sql for sql in executed_sql if "FROM document_blocks" in sql]
    assert len(block_selects) == 1
    assert "SELECT document_blocks.id" in block_selects[0]
    assert "raw_content" not in block_selects[0]


def test_document_parser_omits_embedding_vector_json_on_postgres(
    monkeypatch,
    session_factory,
    tmp_path,
):
    monkeypatch.setattr(settings, "uploads_dir", str(tmp_path), raising=False)
    file_path = tmp_path / "pg-parse.docx"
    file_path.write_bytes(
        _build_docx(
            [
                ("Liability", "Heading 1"),
                ("The liability cap is limited to $500,000.", None),
            ]
        )
    )
    with session_factory() as session:
        project = Project(name="PG Parser", description="Test")
        session.add(project)
        session.flush()
        document = Document(project_id=project.id, title="PG Doc", document_type="CONTRACT")
        session.add(document)
        session.flush()
        version = DocumentVersion(
            document_id=document.id,
            version_label="v1.0",
            file_name="pg-parse.docx",
            file_path="pg-parse.docx",
            parse_status="pending",
        )
        session.add(version)
        session.commit()
        version_id = version.id

    monkeypatch.setattr(rag_service, "_session_uses_postgres", lambda _session: True)

    with session_factory() as session:
        version = session.get(DocumentVersion, version_id)
        parsed = document_parser.parse_document_version(session, version)
        blocks = list(
            session.scalars(
                select(DocumentBlock)
                .where(DocumentBlock.parse_run_id == parsed.active_parse_run_id)
                .order_by(DocumentBlock.order_index)
            )
        )

    assert blocks
    assert all(block.embedding_provider == "local-hash" for block in blocks)
    assert all(block.embedding_vector is not None for block in blocks)
    assert all(block.embedding_vector_json is None for block in blocks)


def _legacy_embed_text(text: str) -> list[float]:
    import hashlib
    import math
    import re
    from collections import Counter

    legacy_re = re.compile(r"[A-Za-z0-9$]+")
    tokens = [token.lower() for token in legacy_re.findall(text)]
    if not tokens:
        return [0.0] * EMBEDDING_DIMENSIONS

    counts = Counter(tokens)
    vector = [0.0] * EMBEDDING_DIMENSIONS
    for token, count in counts.items():
        digest = hashlib.sha1(token.encode("utf-8")).digest()
        index = int.from_bytes(digest[:2], byteorder="big") % EMBEDDING_DIMENSIONS
        sign = 1.0 if digest[2] % 2 == 0 else -1.0
        vector[index] += sign * float(count)

    magnitude = math.sqrt(sum(value * value for value in vector))
    if magnitude == 0:
        return [0.0] * EMBEDDING_DIMENSIONS
    return [round(value / magnitude, 6) for value in vector]


@pytest.mark.parametrize(
    "sample",
    [
        "The liability cap is limited to $500,000.",
        "Payment of $5,000 is due within 30 days under foo_bar_clause.",
        "Section 2.1: Confidential Information and IP Ownership (2026).",
        "$$$ 100% SLA",
        "",
    ],
)
def test_embed_text_english_parity_with_legacy_algorithm(sample: str):
    assert rag_service.embed_text(sample) == _legacy_embed_text(sample)


def test_embed_text_vietnamese_vectors_are_meaningful_and_accent_insensitive():
    import unicodedata

    accented = "Điều 5: Phạt chậm thanh toán 5% giá trị hợp đồng"
    unaccented = "Dieu 5: Phat cham thanh toan 5% gia tri hop dong"
    nfd_accented = unicodedata.normalize("NFD", accented)

    accented_vec = rag_service.embed_text(accented)
    unaccented_vec = rag_service.embed_text(unaccented)
    nfd_vec = rag_service.embed_text(nfd_accented)
    unrelated_vec = rag_service.embed_text("Bảo mật thông tin khách hàng")

    assert any(value != 0.0 for value in accented_vec)
    assert accented_vec == unaccented_vec
    assert accented_vec == nfd_vec
    assert rag_service.cosine_similarity(accented_vec, unaccented_vec) == pytest.approx(1.0)
    assert rag_service.cosine_similarity(accented_vec, unrelated_vec) < 0.5

