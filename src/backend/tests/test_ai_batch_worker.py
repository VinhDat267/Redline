from datetime import timedelta
from io import BytesIO
from threading import Event

from docx import Document as DocxDocument
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.dialects import postgresql

from app.core.config import settings
from app.models import AIBatchJob, AIBatchJobItem, AIReviewDraft, ChangeItem
from app.main import create_app
from app.models.mixins import utcnow
from app.services.llm_adapter import NormalizedAIReviewDraft


def _build_compare_docx(requirement_lines: list[str]) -> bytes:
    document = DocxDocument()
    document.add_paragraph("Requirements", style="Heading 1")
    for requirement_line in requirement_lines:
        document.add_paragraph(requirement_line)

    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _create_compare_run(
    client,
    auth_headers,
    *,
    source_lines: list[str] | None = None,
    target_lines: list[str] | None = None,
) -> int:
    source_lines = source_lines or [
        "The system shall support login.",
        "The system shall write audit logs.",
    ]
    target_lines = target_lines or [
        "The system shall support secure login.",
        "The system shall write tamper-proof audit logs.",
    ]

    project_response = client.post(
        "/api/v1/projects",
        json={"name": "AI Batch Worker Project", "description": "Batch worker coverage"},
        headers=auth_headers,
    )
    assert project_response.status_code == 201
    project_id = project_response.json()["data"]["id"]

    document_response = client.post(
        f"/api/v1/projects/{project_id}/documents",
        json={
            "title": "AI Batch Worker Spec",
            "document_type": "SPEC",
            "description": "AI batch worker target document",
        },
        headers=auth_headers,
    )
    assert document_response.status_code == 201
    document_id = document_response.json()["data"]["id"]

    source_response = client.post(
        f"/api/v1/documents/{document_id}/versions",
        files={
            "file": (
                "ai-batch-source.docx",
                _build_compare_docx(source_lines),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        data={"version_label": "v1.0", "notes": "AI batch source"},
        headers=auth_headers,
    )
    assert source_response.status_code == 201
    source_version_id = source_response.json()["data"]["id"]

    target_response = client.post(
        f"/api/v1/documents/{document_id}/versions",
        files={
            "file": (
                "ai-batch-target.docx",
                _build_compare_docx(target_lines),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        data={"version_label": "v1.1", "notes": "AI batch target"},
        headers=auth_headers,
    )
    assert target_response.status_code == 201
    target_version_id = target_response.json()["data"]["id"]

    assert client.post(f"/api/v1/document-versions/{source_version_id}/parse", headers=auth_headers).status_code == 200
    assert client.post(f"/api/v1/document-versions/{target_version_id}/parse", headers=auth_headers).status_code == 200

    compare_response = client.post(
        f"/api/v1/documents/{document_id}/compare-runs",
        json={"source_version_id": source_version_id, "target_version_id": target_version_id},
        headers=auth_headers,
    )
    assert compare_response.status_code == 201
    return compare_response.json()["data"]["id"]


def test_create_batch_job_caps_ai_review_items_without_truncating_compare_truth(
    client,
    auth_headers,
    session_factory,
    monkeypatch,
):
    compare_run_id = _create_compare_run(
        client,
        auth_headers,
        source_lines=[
            "I like apples.",
            "I like bananas.",
        ],
        target_lines=[
            "I like apples and pears.",
            "I like bananas.",
            "I like grapes.",
            "I like oranges.",
        ],
    )

    from app.services import ai_batch_jobs as ai_batch_job_service

    monkeypatch.setattr(settings, "ai_review_max_items_per_job", 2)

    with session_factory() as session:
        all_change_types = list(
            session.scalars(
                select(ChangeItem.change_type)
                .where(ChangeItem.compare_run_id == compare_run_id)
                .order_by(ChangeItem.id)
            )
        )
        created_job = ai_batch_job_service.create_compare_run_ai_batch_job(
            session,
            compare_run_id=compare_run_id,
            actor_user_id=1,
            force_regenerate=False,
        )
        session.commit()

    assert all_change_types == ["modified", "added", "added"]
    assert created_job["requested_count"] == 2

    with session_factory() as session:
        requested_change_types = list(
            session.scalars(
                select(ChangeItem.change_type)
                .join(AIBatchJobItem, AIBatchJobItem.change_item_id == ChangeItem.id)
                .where(AIBatchJobItem.job_id == created_job["job_id"])
                .order_by(AIBatchJobItem.id)
            )
        )

    assert requested_change_types == ["modified", "added"]


def test_create_batch_job_reuses_active_job(client, auth_headers, session_factory):
    compare_run_id = _create_compare_run(client, auth_headers)

    from app.services import ai_batch_jobs as ai_batch_job_service

    with session_factory() as session:
        first_job = ai_batch_job_service.create_compare_run_ai_batch_job(
            session,
            compare_run_id=compare_run_id,
            actor_user_id=1,
            force_regenerate=False,
        )
        session.commit()

    with session_factory() as session:
        second_job = ai_batch_job_service.create_compare_run_ai_batch_job(
            session,
            compare_run_id=compare_run_id,
            actor_user_id=1,
            force_regenerate=False,
        )
        session.commit()

        jobs = list(session.scalars(select(AIBatchJob).order_by(AIBatchJob.id)))
        items = list(
            session.scalars(
                select(AIBatchJobItem)
                .join(AIBatchJob, AIBatchJob.id == AIBatchJobItem.job_id)
                .where(AIBatchJob.compare_run_id == compare_run_id)
                .order_by(AIBatchJobItem.id)
            )
        )

    assert first_job["job_id"] == second_job["job_id"]
    assert len(jobs) == 1
    assert len(items) == 2
    assert all(item.status == "queued" for item in items)


def test_create_batch_job_recovers_when_active_job_wins_concurrent_race(
    client,
    auth_headers,
    session_factory,
    monkeypatch,
):
    compare_run_id = _create_compare_run(client, auth_headers)

    from app.services import ai_batch_jobs as ai_batch_job_service

    winning_job: dict[str, object] = {}

    with session_factory() as racing_session:
        original_flush = racing_session.flush
        flush_calls = 0

        def flush_after_competing_job(*args, **kwargs):
            nonlocal flush_calls, winning_job
            flush_calls += 1
            if flush_calls == 1:
                with session_factory() as competing_session:
                    winning_job = ai_batch_job_service.create_compare_run_ai_batch_job(
                        competing_session,
                        compare_run_id=compare_run_id,
                        actor_user_id=1,
                        force_regenerate=False,
                    )
                    competing_session.commit()
            return original_flush(*args, **kwargs)

        monkeypatch.setattr(racing_session, "flush", flush_after_competing_job)

        recovered_job = ai_batch_job_service.create_compare_run_ai_batch_job(
            racing_session,
            compare_run_id=compare_run_id,
            actor_user_id=1,
            force_regenerate=False,
        )

    assert recovered_job["job_id"] == winning_job["job_id"]
    assert recovered_job["active"] is True

    with session_factory() as session:
        jobs = list(session.scalars(select(AIBatchJob).where(AIBatchJob.compare_run_id == compare_run_id)))
    assert len(jobs) == 1


def test_process_next_batch_job_updates_drafts_and_job_counts(
    client,
    auth_headers,
    session_factory,
    monkeypatch,
):
    compare_run_id = _create_compare_run(client, auth_headers)

    from app.services import ai_batch_jobs as ai_batch_job_service

    class StubAdapter:
        def __init__(self):
            self.calls = 0

        def generate_ai_review_draft(self, payload):
            self.calls += 1
            if self.calls == 1:
                return NormalizedAIReviewDraft(
                    suggested_assignee_user_id=1,
                    recommended_review_status="in_review",
                    explanation=f"Generated draft for item {payload['change_item_id']}",
                    risk_level="medium",
                    draft_comment="Verify the authentication impact.",
                    suggested_checks="Review impacted authentication tests.",
                    confidence=0.81,
                    generation_status="generated",
                    provider_used="gemini",
                    fallback_used=False,
                    error_message=None,
                )

            return NormalizedAIReviewDraft(
                suggested_assignee_user_id=None,
                recommended_review_status="open",
                explanation="AI draft generation failed.",
                risk_level=None,
                draft_comment=None,
                suggested_checks=None,
                confidence=None,
                generation_status="failed",
                provider_used="openai",
                fallback_used=True,
                error_message="fallback provider unavailable",
            )

    monkeypatch.setattr(ai_batch_job_service, "get_llm_adapter", lambda: StubAdapter())

    with session_factory() as session:
        created_job = ai_batch_job_service.create_compare_run_ai_batch_job(
            session,
            compare_run_id=compare_run_id,
            actor_user_id=1,
            force_regenerate=False,
        )
        session.commit()

    processed = ai_batch_job_service.process_next_ai_batch_job(
        session_factory,
        concurrency=1,
    )

    assert processed is True

    with session_factory() as session:
        job = session.get(AIBatchJob, created_job["job_id"])
        assert job is not None
        assert job.status == "completed_with_failures"
        assert job.processed_count == 2
        assert job.generated_count == 1
        assert job.failed_count == 1

        items = list(
            session.scalars(
                select(AIBatchJobItem)
                .where(AIBatchJobItem.job_id == job.id)
                .order_by(AIBatchJobItem.id)
            )
        )
        assert [item.status for item in items] == ["generated", "failed"]

        drafts = list(
            session.scalars(
                select(AIReviewDraft)
                .join(ChangeItem, ChangeItem.id == AIReviewDraft.change_item_id)
                .where(ChangeItem.compare_run_id == compare_run_id)
                .order_by(AIReviewDraft.change_item_id)
            )
        )
        assert len(drafts) == 2
        assert drafts[0].generation_status == "generated"
        assert drafts[1].generation_status == "failed"


def test_process_next_batch_job_groups_ai_review_provider_calls(
    client,
    auth_headers,
    session_factory,
    monkeypatch,
):
    compare_run_id = _create_compare_run(client, auth_headers)

    from app.services import ai_batch_jobs as ai_batch_job_service

    class StubAdapter:
        def __init__(self):
            self.batch_calls: list[list[int]] = []
            self.single_calls = 0

        def generate_ai_review_drafts_batch(self, payloads):
            change_item_ids = [int(payload["change_item_id"]) for payload in payloads]
            self.batch_calls.append(change_item_ids)
            return [
                NormalizedAIReviewDraft(
                    suggested_assignee_user_id=1,
                    recommended_review_status="in_review",
                    explanation=f"Generated batch draft for item {change_item_id}",
                    risk_level="medium",
                    draft_comment="Verify the batch-generated review.",
                    suggested_checks="Review impacted legal clauses.",
                    confidence=0.82,
                    generation_status="generated",
                    provider_used="gemini",
                    fallback_used=False,
                    error_message=None,
                )
                for change_item_id in change_item_ids
            ]

        def generate_ai_review_draft(self, payload):
            self.single_calls += 1
            return NormalizedAIReviewDraft(
                suggested_assignee_user_id=None,
                recommended_review_status="open",
                explanation="Single generation should not be used for a batch-capable adapter.",
                risk_level=None,
                draft_comment=None,
                suggested_checks=None,
                confidence=None,
                generation_status="failed",
                provider_used="stub",
                fallback_used=False,
                error_message="single path used",
            )

    adapter = StubAdapter()
    monkeypatch.setattr(ai_batch_job_service, "get_llm_adapter", lambda: adapter)
    monkeypatch.setattr(settings, "ai_review_batch_size", 2)
    monkeypatch.setattr(settings, "ai_batch_inter_item_delay", 0.0)

    with session_factory() as session:
        created_job = ai_batch_job_service.create_compare_run_ai_batch_job(
            session,
            compare_run_id=compare_run_id,
            actor_user_id=1,
            force_regenerate=False,
        )
        session.commit()

    processed = ai_batch_job_service.process_next_ai_batch_job(
        session_factory,
        concurrency=1,
    )

    assert processed is True
    assert len(adapter.batch_calls) == 1
    assert len(adapter.batch_calls[0]) == 2
    assert adapter.single_calls == 0

    with session_factory() as session:
        job = session.get(AIBatchJob, created_job["job_id"])
        assert job is not None
        assert job.status == "completed"
        assert job.processed_count == 2
        assert job.generated_count == 2
        assert job.failed_count == 0


def test_recover_stale_running_job_requeues_job_and_item(client, auth_headers, session_factory):
    compare_run_id = _create_compare_run(client, auth_headers)

    from app.services import ai_batch_jobs as ai_batch_job_service

    with session_factory() as session:
        created_job = ai_batch_job_service.create_compare_run_ai_batch_job(
            session,
            compare_run_id=compare_run_id,
            actor_user_id=1,
            force_regenerate=False,
        )
        session.commit()

        job = session.get(AIBatchJob, created_job["job_id"])
        assert job is not None
        first_item = session.scalar(
            select(AIBatchJobItem)
            .where(AIBatchJobItem.job_id == job.id)
            .order_by(AIBatchJobItem.id)
        )
        assert first_item is not None

        stale_time = utcnow() - timedelta(minutes=20)
        job.status = "running"
        job.last_heartbeat_at = stale_time
        first_item.status = "running"
        first_item.last_heartbeat_at = stale_time
        session.add(job)
        session.add(first_item)
        session.commit()

    with session_factory() as session:
        recovered_count = ai_batch_job_service.requeue_stale_ai_batch_jobs(
            session,
            item_stale_after=timedelta(minutes=5),
            job_stale_after=timedelta(minutes=10),
        )
        session.commit()

        job = session.get(AIBatchJob, created_job["job_id"])
        first_item = session.scalar(
            select(AIBatchJobItem)
            .where(AIBatchJobItem.job_id == created_job["job_id"])
            .order_by(AIBatchJobItem.id)
        )

    assert recovered_count == 1
    assert job is not None and job.status == "queued"
    assert first_item is not None and first_item.status == "queued"


def test_queued_job_claim_statement_uses_postgres_skip_locked():
    from app.services.ai_batch_jobs import _queued_job_claim_statement

    compiled_sql = str(_queued_job_claim_statement().compile(dialect=postgresql.dialect()))

    assert "FOR UPDATE SKIP LOCKED" in compiled_sql


def test_ai_batch_worker_wake_triggers_processing(monkeypatch, session_factory):
    from app.services.ai_batch_worker import AIBatchWorker

    processed = Event()

    def fake_process_next_job(next_session_factory, *, concurrency):
        assert next_session_factory is session_factory
        assert concurrency == 2
        processed.set()
        return False

    worker = AIBatchWorker(
        session_factory,
        concurrency=2,
        poll_interval_seconds=60,
        process_next_job=fake_process_next_job,
    )

    worker.start()
    worker.wake()

    assert processed.wait(timeout=2), "worker did not process after wake()"

    worker.stop()


def test_create_app_can_disable_ai_batch_worker(session_factory):
    application = create_app(session_factory=session_factory, start_ai_worker=False)

    with TestClient(application):
        assert getattr(application.state, "ai_batch_worker", None) is None


def test_chunked_by_budget_measures_change_items_not_job_item_ids(
    client,
    auth_headers,
    session_factory,
):
    from app.services import ai_batch_jobs as ai_batch_job_service

    # First compare run creates ChangeItem IDs 1 & 2 with short content
    _create_compare_run(
        client,
        auth_headers,
        source_lines=["Short a.", "Short b."],
        target_lines=["Short a1.", "Short b1."],
    )
    # Second compare run creates ChangeItem IDs 3 & 4 with large content (~1500 chars each)
    large_a = "A" * 1500
    large_b = "B" * 1500
    second_compare_run_id = _create_compare_run(
        client,
        auth_headers,
        source_lines=["Old A", "Old B"],
        target_lines=[large_a, large_b],
    )

    with session_factory() as session:
        created_job = ai_batch_job_service.create_compare_run_ai_batch_job(
            session,
            compare_run_id=second_compare_run_id,
            actor_user_id=1,
            force_regenerate=False,
        )
        session.commit()

        job_items = list(
            session.scalars(
                select(AIBatchJobItem)
                .where(AIBatchJobItem.job_id == created_job["job_id"])
                .order_by(AIBatchJobItem.id)
            )
        )
        assert len(job_items) == 2
        assert [item.id for item in job_items] == [1, 2]
        assert [item.change_item_id for item in job_items] == [3, 4]

        batches = ai_batch_job_service._chunked_by_budget(
            [item.id for item in job_items],
            session,
            max_chars=2000,
            max_items=10,
        )

    assert batches == [[1], [2]]


def test_requeued_job_preserves_terminal_items_and_finalizes_all_terminal_job(
    client,
    auth_headers,
    session_factory,
    monkeypatch,
):
    from app.services import ai_batch_jobs as ai_batch_job_service

    compare_run_id = _create_compare_run(client, auth_headers)

    with session_factory() as session:
        created_job = ai_batch_job_service.create_compare_run_ai_batch_job(
            session,
            compare_run_id=compare_run_id,
            actor_user_id=1,
            force_regenerate=False,
        )
        session.commit()
        job_id = created_job["job_id"]

        items = list(
            session.scalars(
                select(AIBatchJobItem)
                .where(AIBatchJobItem.job_id == job_id)
                .order_by(AIBatchJobItem.id)
            )
        )
        assert len(items) == 2
        job = session.get(AIBatchJob, job_id)
        assert job is not None

        stale_time = utcnow() - timedelta(minutes=20)
        job.status = "running"
        job.last_heartbeat_at = stale_time
        items[0].status = "generated"
        items[0].provider_used = "gemini"
        items[0].last_heartbeat_at = stale_time
        items[1].status = "queued"
        session.add_all([job, items[0], items[1]])
        session.commit()
        item1_id, item2_id = items[0].id, items[1].id
        item2_change_id = items[1].change_item_id

    # Requeue stale job: item 1 must stay "generated"
    with session_factory() as session:
        requeued = ai_batch_job_service.requeue_stale_ai_batch_jobs(
            session,
            item_stale_after=timedelta(minutes=5),
            job_stale_after=timedelta(minutes=10),
        )
        session.commit()
        assert requeued == 1
        item1 = session.get(AIBatchJobItem, item1_id)
        item2 = session.get(AIBatchJobItem, item2_id)
        assert item1 is not None and item1.status == "generated"
        assert item2 is not None and item2.status == "queued"

    # Even if _process_batch_job_items is handed both item1 and item2, item1 must NOT be overwritten
    called_change_ids: list[int] = []

    class PartialStubAdapter:
        def generate_ai_review_drafts_batch(self, payloads):
            for p in payloads:
                called_change_ids.append(int(p["change_item_id"]))
                assert p["project_members"]
                assert all("email" not in member for member in p["project_members"])
            return [
                NormalizedAIReviewDraft(
                    suggested_assignee_user_id=1,
                    recommended_review_status="open",
                    explanation="Processed remaining item",
                    risk_level="low",
                    draft_comment=None,
                    suggested_checks=None,
                    confidence=0.8,
                    generation_status="generated",
                    provider_used="gemini",
                    fallback_used=False,
                    error_message=None,
                )
                for _ in payloads
            ]

    ai_batch_job_service._process_batch_job_items(
        session_factory,
        [item1_id, item2_id],
        adapter=PartialStubAdapter(),
    )

    assert called_change_ids == [item2_change_id]
    with session_factory() as session:
        item1 = session.get(AIBatchJobItem, item1_id)
        item2 = session.get(AIBatchJobItem, item2_id)
        job = session.get(AIBatchJob, job_id)
        assert item1 is not None and item1.status == "generated"
        assert item1.provider_used == "gemini"
        assert item2 is not None and item2.status == "generated"
        assert job is not None and job.status == "completed"

    # Now test a queued job whose items are ALL already "generated"
    compare_run_id_2 = _create_compare_run(client, auth_headers)
    with session_factory() as session:
        job2_summary = ai_batch_job_service.create_compare_run_ai_batch_job(
            session,
            compare_run_id=compare_run_id_2,
            actor_user_id=1,
            force_regenerate=False,
        )
        session.commit()
        job2_id = job2_summary["job_id"]
        job2_items = list(
            session.scalars(
                select(AIBatchJobItem).where(AIBatchJobItem.job_id == job2_id)
            )
        )
        for it in job2_items:
            it.status = "generated"
            it.provider_used = "gemini"
            session.add(it)
        session.commit()

    class FailIfCalledAdapter:
        def generate_ai_review_drafts_batch(self, payloads):
            raise AssertionError("Adapter should not be called when all items are terminal")

        def generate_ai_review_draft(self, payload):
            raise AssertionError("Adapter should not be called when all items are terminal")

    monkeypatch.setattr(ai_batch_job_service, "get_llm_adapter", lambda: FailIfCalledAdapter())

    processed = ai_batch_job_service.process_next_ai_batch_job(session_factory, concurrency=1)
    assert processed is True

    with session_factory() as session:
        job2 = session.get(AIBatchJob, job2_id)
        assert job2 is not None
        assert job2.status == "completed"
        assert job2.completed_at is not None
        assert job2.processed_count == 2
        assert job2.generated_count == 2
        assert job2.failed_count == 0


def test_batch_job_sanitizes_internal_errors_and_worker_logs_exceptions(
    client,
    auth_headers,
    session_factory,
    monkeypatch,
    caplog,
):
    import logging
    from app.services import ai_batch_jobs as ai_batch_job_service
    from app.services.ai_batch_worker import AIBatchWorker

    compare_run_id = _create_compare_run(client, auth_headers)
    with session_factory() as session:
        created_job = ai_batch_job_service.create_compare_run_ai_batch_job(
            session,
            compare_run_id=compare_run_id,
            actor_user_id=1,
            force_regenerate=False,
        )
        session.commit()
        job_id = created_job["job_id"]

    class CrashingAdapter:
        def generate_ai_review_drafts_batch(self, payloads):
            raise RuntimeError("postgresql://dbadmin:supersecret@internal-db:5432/redline")

    monkeypatch.setattr(ai_batch_job_service, "get_llm_adapter", lambda: CrashingAdapter())

    with caplog.at_level(logging.ERROR):
        processed = ai_batch_job_service.process_next_ai_batch_job(session_factory, concurrency=1)

    assert processed is True
    with session_factory() as session:
        job = session.get(AIBatchJob, job_id)
        items = list(session.scalars(select(AIBatchJobItem).where(AIBatchJobItem.job_id == job_id)))
        assert job is not None
        assert job.status == "completed_with_failures"
        assert all(item.status == "failed" for item in items)
        assert all(item.error_message and "supersecret" not in item.error_message for item in items)
        assert all("postgresql://" not in (item.error_message or "") for item in items)
    assert any("supersecret" in record.getMessage() or "supersecret" in caplog.text for record in caplog.records)

    caplog.clear()
    called = Event()

    def crashing_process_next_job(next_session_factory, *, concurrency):
        called.set()
        raise RuntimeError("worker loop boom")

    worker = AIBatchWorker(
        session_factory,
        concurrency=1,
        poll_interval_seconds=60,
        process_next_job=crashing_process_next_job,
    )
    with caplog.at_level(logging.ERROR):
        worker.start()
        worker.wake()
        assert called.wait(timeout=2)
        worker.stop()

    assert "worker loop boom" in caplog.text


def test_ai_batch_worker_uses_sqlite_session_factory_dialect_and_stops_promptly_multi_thread(
    monkeypatch,
):
    import time
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.core.config import settings
    from app.services.ai_batch_worker import AIBatchWorker

    # Even if global settings point to Postgres, a SQLite-bound session_factory must spawn only 1 task worker.
    monkeypatch.setattr(settings, "database_url", "postgresql+psycopg://u:p@127.0.0.1:5432/redline")
    sqlite_engine = create_engine("sqlite:///:memory:")
    sqlite_sf = sessionmaker(autocommit=False, autoflush=False, bind=sqlite_engine)
    sqlite_worker = AIBatchWorker(
        sqlite_sf,
        concurrency=4,
        poll_interval_seconds=60.0,
        process_next_job=lambda _sf, *, concurrency: False,
        process_next_task_job=lambda _sf: False,
    )
    try:
        sqlite_worker.start()
        assert len(sqlite_worker._task_threads) == 1
    finally:
        sqlite_worker.stop()
        sqlite_engine.dispose()

    # For non-SQLite (unbound mock sessionmaker with Postgres settings), multiple task threads wake & stop immediately.
    unbound_pg_sf = sessionmaker()
    woke_count = 0
    woke_event = Event()

    def quick_task(_sf):
        nonlocal woke_count
        woke_count += 1
        woke_event.set()
        return False

    pg_worker = AIBatchWorker(
        unbound_pg_sf,
        concurrency=3,
        poll_interval_seconds=60.0,
        process_next_job=lambda _sf, *, concurrency: False,
        process_next_task_job=quick_task,
    )
    started_stop = None
    try:
        pg_worker.start()
        assert len(pg_worker._task_threads) == 3
        assert woke_event.wait(timeout=2.0)
        started_stop = time.monotonic()
        pg_worker.stop()
        stop_elapsed = time.monotonic() - started_stop
        assert stop_elapsed < 2.0
    finally:
        if started_stop is None:
            pg_worker.stop()


