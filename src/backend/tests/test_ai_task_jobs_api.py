from io import BytesIO

from docx import Document as DocxDocument
from sqlalchemy import select

from app.models import ChangeItem
from app.services.llm_adapter import (
    NormalizedAIReviewDraft,
    NormalizedAISummaryDraft,
    NormalizedRequirementCandidate,
    NormalizedRequirementExtractionResult,
    NormalizedTraceabilitySuggestion,
    NormalizedTraceabilitySuggestionResult,
)


def _build_docx(lines: list[str]) -> bytes:
    doc = DocxDocument()
    doc.add_paragraph("1. Security Requirements", style="Heading 1")
    for line in lines:
        doc.add_paragraph(line)
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _seed_compare_context(client, auth_headers, session_factory) -> dict[str, int]:
    proj = client.post("/api/v1/projects", json={"name": "Async AI Queue Project"}, headers=auth_headers)
    assert proj.status_code == 201
    project_id = proj.json()["data"]["id"]

    doc = client.post(
        f"/api/v1/projects/{project_id}/documents",
        json={"title": "Security SLA", "document_type": "SLA"},
        headers=auth_headers,
    )
    assert doc.status_code == 201
    document_id = doc.json()["data"]["id"]

    v1_resp = client.post(
        f"/api/v1/documents/{document_id}/versions",
        data={"version_label": "v1"},
        files={
            "file": (
                "v1.docx",
                _build_docx(["Provider shall encrypt data in transit."]),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        headers=auth_headers,
    )
    v2_resp = client.post(
        f"/api/v1/documents/{document_id}/versions",
        data={"version_label": "v2"},
        files={
            "file": (
                "v2.docx",
                _build_docx(["Provider shall encrypt all customer data in transit and at rest."]),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        headers=auth_headers,
    )
    v1_id = v1_resp.json()["data"]["id"]
    v2_id = v2_resp.json()["data"]["id"]
    assert client.post(f"/api/v1/document-versions/{v1_id}/parse", headers=auth_headers).status_code == 200
    assert client.post(f"/api/v1/document-versions/{v2_id}/parse", headers=auth_headers).status_code == 200

    req_resp = client.post(
        f"/api/v1/projects/{project_id}/requirements",
        json={
            "document_id": document_id,
            "requirement_code": "SEC-001",
            "title": "Encryption at rest and in transit",
            "status": "active",
        },
        headers=auth_headers,
    )
    assert req_resp.status_code == 201

    cmp_resp = client.post(
        f"/api/v1/documents/{document_id}/compare-runs",
        json={"source_version_id": v1_id, "target_version_id": v2_id},
        headers=auth_headers,
    )
    assert cmp_resp.status_code == 201
    compare_run_id = cmp_resp.json()["data"]["id"]

    with session_factory() as session:
        change_item = session.scalar(
            select(ChangeItem).where(ChangeItem.compare_run_id == compare_run_id).order_by(ChangeItem.id)
        )
        assert change_item is not None
        change_item_id = change_item.id

    return {
        "project_id": project_id,
        "document_id": document_id,
        "v1_id": v1_id,
        "v2_id": v2_id,
        "compare_run_id": compare_run_id,
        "change_item_id": change_item_id,
    }


def test_ai_summary_async_mode_queues_deduplicates_and_completes_via_worker(
    client,
    auth_headers,
    register_user,
    session_factory,
    monkeypatch,
):
    from app.services import ai_summary as ai_summary_service
    from app.services import ai_task_jobs as ai_task_job_service

    ctx = _seed_compare_context(client, auth_headers, session_factory)

    class StubSummaryAdapter:
        def generate_ai_summary_draft(self, payload):
            return NormalizedAISummaryDraft(
                summary_text="Executive summary: encryption scope expanded to cover data at rest.",
                provider_used="gemini",
                fallback_used=False,
                error_message=None,
            )

    monkeypatch.setattr(ai_summary_service, "get_llm_adapter", lambda: StubSummaryAdapter())

    enqueue_resp = client.post(
        f"/api/v1/compare-runs/{ctx['compare_run_id']}/ai-summary-drafts/generate?async_mode=true",
        headers=auth_headers,
    )
    assert enqueue_resp.status_code == 202
    job_data = enqueue_resp.json()["data"]
    assert job_data["status"] == "queued"
    assert job_data["task_type"] == "ai_summary"
    assert job_data["active"] is True

    # Deduplicates active job for same target.
    dup_resp = client.post(
        f"/api/v1/compare-runs/{ctx['compare_run_id']}/ai-summary-drafts/jobs",
        headers=auth_headers,
    )
    assert dup_resp.status_code == 202
    assert dup_resp.json()["data"]["job_id"] == job_data["job_id"]

    # Non-member cannot inspect job.
    outsider = register_user(email="outsider-aijob@example.com", display_name="Outsider")
    assert client.get(f"/api/v1/ai-jobs/{job_data['job_id']}", headers=outsider["headers"]).status_code == 404

    # Background worker processes the queued job.
    processed = ai_task_job_service.process_next_ai_task_job(session_factory)
    assert processed is True

    poll_resp = client.get(f"/api/v1/ai-jobs/{job_data['job_id']}", headers=auth_headers)
    assert poll_resp.status_code == 200
    completed = poll_resp.json()["data"]
    assert completed["status"] == "completed"
    assert completed["active"] is False
    assert "encryption scope expanded" in completed["result"]["summary_text"]


def test_single_ai_review_traceability_and_requirement_candidates_run_in_background_queue(
    client,
    auth_headers,
    session_factory,
    monkeypatch,
):
    from app.services import ai_review_drafts as ai_review_service
    from app.services import ai_task_jobs as ai_task_job_service
    from app.services import ai_traceability as ai_traceability_service
    from app.services import requirement_candidates as candidate_service

    ctx = _seed_compare_context(client, auth_headers, session_factory)

    class StubAdapter:
        def generate_ai_review_draft(self, payload):
            return NormalizedAIReviewDraft(
                explanation="Adds encryption-at-rest requirement.",
                risk_level="medium",
                recommended_review_status="in_review",
                suggested_assignee_user_id=None,
                draft_comment="Confirm KMS key management obligations.",
                suggested_checks="Verify encryption standard",
                confidence=0.88,
                generation_status="generated",
                provider_used="gemini",
                fallback_used=False,
                error_message=None,
            )

        def generate_traceability_suggestions(self, payload):
            return NormalizedTraceabilitySuggestionResult(
                suggestions=[
                    NormalizedTraceabilitySuggestion(
                        requirement_code="SEC-001",
                        title="Encryption at rest and in transit",
                        confidence=0.92,
                        rationale="Clause directly updates encryption scope.",
                        relevance_type="directly_affected",
                    )
                ],
                provider_used="gemini",
                fallback_used=False,
                error_message=None,
            )

        def generate_requirement_candidates(self, payload):
            return NormalizedRequirementExtractionResult(
                candidates=[
                    NormalizedRequirementCandidate(
                        requirement_code="REQ-ENC-1",
                        title="Encrypt data at rest",
                        description="All customer data must be encrypted at rest.",
                        source_section="1. Security Requirements",
                        source_block_key=payload["blocks"][0]["block_key"],
                        confidence=0.91,
                    )
                ],
                provider_used="gemini",
                fallback_used=False,
                error_message=None,
            )

    monkeypatch.setattr(ai_review_service, "get_llm_adapter", lambda: StubAdapter())
    monkeypatch.setattr(ai_traceability_service, "get_llm_adapter", lambda: StubAdapter())
    monkeypatch.setattr(candidate_service, "get_llm_adapter", lambda: StubAdapter())

    r1 = client.post(
        f"/api/v1/change-items/{ctx['change_item_id']}/ai-review-draft/generate?async_mode=true",
        json={"force_regenerate": True, "use_rag": False},
        headers=auth_headers,
    )
    assert r1.status_code == 202
    j1 = r1.json()["data"]["job_id"]

    r2 = client.post(
        f"/api/v1/change-items/{ctx['change_item_id']}/suggest-links?async_mode=true",
        headers=auth_headers,
    )
    assert r2.status_code == 202
    j2 = r2.json()["data"]["job_id"]

    r3 = client.post(
        f"/api/v1/document-versions/{ctx['v2_id']}/requirement-candidates/generate?async_mode=true",
        json={"force_regenerate": True},
        headers=auth_headers,
    )
    assert r3.status_code == 202
    j3 = r3.json()["data"]["job_id"]

    # Drain all 3 background jobs.
    assert ai_task_job_service.process_next_ai_task_job(session_factory) is True
    assert ai_task_job_service.process_next_ai_task_job(session_factory) is True
    assert ai_task_job_service.process_next_ai_task_job(session_factory) is True
    assert ai_task_job_service.process_next_ai_task_job(session_factory) is False

    d1 = client.get(f"/api/v1/ai-jobs/{j1}", headers=auth_headers).json()["data"]
    assert d1["status"] == "completed"
    assert d1["result"]["ai_review_draft"]["explanation"] == "Adds encryption-at-rest requirement."

    d2 = client.get(f"/api/v1/ai-jobs/{j2}", headers=auth_headers).json()["data"]
    assert d2["status"] == "completed"
    assert len(d2["result"]["suggestions"]) == 1
    assert d2["result"]["suggestions"][0]["requirement_code"] == "SEC-001"
    assert d2["result"]["suggestions"][0]["suggestion_token"]

    d3 = client.get(f"/api/v1/ai-jobs/{j3}", headers=auth_headers).json()["data"]
    assert d3["status"] == "completed"
    assert len(d3["result"]["candidates"]) == 1

    # Project listing supports pagination.
    list_resp = client.get(
        f"/api/v1/projects/{ctx['project_id']}/ai-jobs?limit=2&offset=0",
        headers=auth_headers,
    )
    assert list_resp.status_code == 200
    assert len(list_resp.json()["data"]) == 2
    assert list_resp.json()["meta"] == {"total": 3, "limit": 2, "offset": 0, "has_more": True}


def test_prefer_respond_async_header_worker_loop_recovery_and_error_sanitization(
    client,
    auth_headers,
    session_factory,
    monkeypatch,
):
    from datetime import timedelta
    import time
    from sqlalchemy.dialects import postgresql

    from app.models import AITaskJob
    from app.models.mixins import utcnow
    from app.services import ai_summary as ai_summary_service
    from app.services import ai_task_jobs as ai_task_job_service
    from app.services.ai_batch_worker import AIBatchWorker

    ctx = _seed_compare_context(client, auth_headers, session_factory)

    # Postgres claim statement uses SKIP LOCKED.
    compiled_sql = str(
        ai_task_job_service._queued_task_job_claim_statement().compile(dialect=postgresql.dialect())
    )
    assert "FOR UPDATE SKIP LOCKED" in compiled_sql

    class StubSummaryAdapter:
        def generate_ai_summary_draft(self, payload):
            return NormalizedAISummaryDraft(
                summary_text="Processed asynchronously via Prefer header.",
                provider_used="gemini",
                fallback_used=False,
                error_message=None,
            )

    monkeypatch.setattr(ai_summary_service, "get_llm_adapter", lambda: StubSummaryAdapter())

    # RFC 7240 Prefer: respond-async triggers HTTP 202 when a background worker is running.
    worker = AIBatchWorker(session_factory, concurrency=1, poll_interval_seconds=60)
    worker.start()
    client.app.state.ai_batch_worker = worker
    try:
        prefer_headers = {**auth_headers, "Prefer": "respond-async"}
        resp = client.post(
            f"/api/v1/compare-runs/{ctx['compare_run_id']}/ai-summary-drafts/generate",
            headers=prefer_headers,
        )
        assert resp.status_code == 202
        job_id = resp.json()["data"]["job_id"]

        deadline = time.monotonic() + 5.0
        status_value = "queued"
        while time.monotonic() < deadline:
            poll = client.get(f"/api/v1/ai-jobs/{job_id}", headers=auth_headers).json()["data"]
            status_value = poll["status"]
            if status_value in {"completed", "failed"}:
                break
            time.sleep(0.05)
        assert status_value == "completed"
        assert "Prefer header" in poll["result"]["summary_text"]
    finally:
        client.app.state.ai_batch_worker = None
        worker.stop()

    # Stale running job is recovered back to queued, and internal crash secrets are sanitized.
    class CrashingAdapter:
        def generate_ai_summary_draft(self, payload):
            raise RuntimeError("postgresql://admin:topsecret@internal:5432/redline")

    monkeypatch.setattr(ai_summary_service, "get_llm_adapter", lambda: CrashingAdapter())
    resp2 = client.post(
        f"/api/v1/compare-runs/{ctx['compare_run_id']}/ai-summary-drafts/jobs",
        headers=auth_headers,
    )
    assert resp2.status_code == 202
    job2_id = resp2.json()["data"]["job_id"]

    with session_factory() as session:
        job2 = session.get(AITaskJob, job2_id)
        assert job2 is not None
        job2.status = "running"
        job2.last_heartbeat_at = utcnow() - timedelta(minutes=30)
        session.add(job2)
        session.commit()

    with session_factory() as session:
        recovered = ai_task_job_service.requeue_stale_ai_task_jobs(
            session,
            job_stale_after=timedelta(minutes=5),
        )
        session.commit()
        assert recovered == 1

    assert ai_task_job_service.process_next_ai_task_job(session_factory) is True
    failed_poll = client.get(f"/api/v1/ai-jobs/{job2_id}", headers=auth_headers).json()["data"]
    assert failed_poll["status"] == "failed"
    assert failed_poll["error_message"]
    assert "topsecret" not in failed_poll["error_message"]
    assert "postgresql://" not in failed_poll["error_message"]


def test_task_worker_does_not_block_behind_long_batch_job_and_caps_stale_retries(
    client,
    auth_headers,
    session_factory,
    monkeypatch,
):
    from datetime import timedelta
    from threading import Event
    import time

    from app.models import AITaskJob
    from app.models.mixins import utcnow
    from app.services import ai_summary as ai_summary_service
    from app.services import ai_task_jobs as ai_task_job_service
    from app.services.ai_batch_worker import AIBatchWorker

    ctx = _seed_compare_context(client, auth_headers, session_factory)

    class StubSummaryAdapter:
        def generate_ai_summary_draft(self, payload):
            return NormalizedAISummaryDraft(
                summary_text="Completed without waiting for batch job.",
                provider_used="gemini",
                fallback_used=False,
                error_message=None,
            )

    monkeypatch.setattr(ai_summary_service, "get_llm_adapter", lambda: StubSummaryAdapter())

    # Enqueue an interactive AI summary job.
    resp = client.post(
        f"/api/v1/compare-runs/{ctx['compare_run_id']}/ai-summary-drafts/jobs",
        headers=auth_headers,
    )
    assert resp.status_code == 202
    job_id = resp.json()["data"]["job_id"]

    # Simulate a long-running batch job blocking the batch thread until released.
    batch_started = Event()
    release_batch = Event()

    def slow_batch_processor(_sf, *, concurrency):
        batch_started.set()
        release_batch.wait(timeout=5.0)
        return False

    worker = AIBatchWorker(
        session_factory,
        concurrency=2,
        poll_interval_seconds=60,
        process_next_job=slow_batch_processor,
        process_next_task_job=ai_task_job_service.process_next_ai_task_job,
    )
    worker.start()
    try:
        worker.wake()
        assert batch_started.wait(timeout=2.0), "Batch thread should start"

        # Interactive AITaskJob MUST finish while slow_batch_processor is still blocked!
        deadline = time.monotonic() + 3.0
        completed_status = "queued"
        while time.monotonic() < deadline:
            poll = client.get(f"/api/v1/ai-jobs/{job_id}", headers=auth_headers).json()["data"]
            completed_status = poll["status"]
            if completed_status in {"completed", "failed"}:
                break
            time.sleep(0.05)

        assert not release_batch.is_set()
        assert completed_status == "completed"
        assert "without waiting" in poll["result"]["summary_text"]
    finally:
        release_batch.set()
        worker.stop()

    # Stale running job with attempt_count >= MAX_AI_TASK_JOB_ATTEMPTS must fail, not requeue infinitely.
    resp2 = client.post(
        f"/api/v1/compare-runs/{ctx['compare_run_id']}/ai-summary-drafts/jobs",
        headers=auth_headers,
    )
    assert resp2.status_code == 202
    job2_id = resp2.json()["data"]["job_id"]

    with session_factory() as session:
        job2 = session.get(AITaskJob, job2_id)
        assert job2 is not None
        job2.status = "running"
        job2.attempt_count = ai_task_job_service.MAX_AI_TASK_JOB_ATTEMPTS
        job2.last_heartbeat_at = utcnow() - timedelta(minutes=30)
        session.add(job2)
        session.commit()

    with session_factory() as session:
        recovered = ai_task_job_service.requeue_stale_ai_task_jobs(
            session,
            job_stale_after=timedelta(minutes=5),
        )
        session.commit()
        assert recovered == 0
        job2 = session.get(AITaskJob, job2_id)
        assert job2 is not None
        assert job2.status == "failed"
        assert job2.error_message
        assert job2.completed_at is not None


def test_prefer_header_falls_back_to_sync_when_worker_disabled_and_propagates_soft_errors_and_upgrades_force_flag(
    client,
    auth_headers,
    session_factory,
    monkeypatch,
):
    from app.services import ai_summary as ai_summary_service
    from app.services import ai_task_jobs as ai_task_job_service

    ctx = _seed_compare_context(client, auth_headers, session_factory)

    class SoftErrorSummaryAdapter:
        def generate_ai_summary_draft(self, payload):
            return NormalizedAISummaryDraft(
                summary_text="",
                provider_used="none",
                fallback_used=False,
                error_message="Gemini API key is not configured.",
            )

    monkeypatch.setattr(ai_summary_service, "get_llm_adapter", lambda: SoftErrorSummaryAdapter())

    # 1. With test client (start_ai_worker=False -> app.state.ai_batch_worker is None),
    # Prefer: respond-async falls back to synchronous 200 instead of hanging 120s.
    prefer_resp = client.post(
        f"/api/v1/compare-runs/{ctx['compare_run_id']}/ai-summary-drafts/generate",
        headers={**auth_headers, "Prefer": "respond-async"},
    )
    assert prefer_resp.status_code == 200
    assert prefer_resp.json()["error_message"] == "Gemini API key is not configured."

    # 2. Explicit async_mode=true still queues and propagates soft error_message onto AITaskJob.
    async_resp = client.post(
        f"/api/v1/compare-runs/{ctx['compare_run_id']}/ai-summary-drafts/generate?async_mode=true",
        headers=auth_headers,
    )
    assert async_resp.status_code == 202
    job_id = async_resp.json()["data"]["job_id"]
    assert ai_task_job_service.process_next_ai_task_job(session_factory) is True
    job_detail = client.get(f"/api/v1/ai-jobs/{job_id}", headers=auth_headers).json()["data"]
    assert job_detail["error_message"] == "Gemini API key is not configured."

    # 3. Queued job upgrades force_regenerate=False -> True and dedupe does not burn rate limit.
    from app.core.config import settings

    monkeypatch.setattr(settings, "ai_review_draft_rate_limit_max_attempts", 1)
    q1 = client.post(
        f"/api/v1/change-items/{ctx['change_item_id']}/ai-review-draft/jobs",
        json={"force_regenerate": False, "use_rag": True},
        headers=auth_headers,
    )
    assert q1.status_code == 202
    q2 = client.post(
        f"/api/v1/change-items/{ctx['change_item_id']}/ai-review-draft/jobs",
        json={"force_regenerate": True, "use_rag": True},
        headers=auth_headers,
    )
    assert q2.status_code == 202
    assert q2.json()["data"]["job_id"] == q1.json()["data"]["job_id"]

    with session_factory() as session:
        import json
        from app.models import AITaskJob

        queued_job = session.get(AITaskJob, q1.json()["data"]["job_id"])
        assert queued_job is not None
        assert json.loads(queued_job.payload_json or "{}").get("force_regenerate") is True


def test_running_task_job_refreshes_heartbeat_and_uses_interactive_llm_limits(
    client,
    auth_headers,
    session_factory,
    monkeypatch,
):
    from datetime import UTC, timedelta
    from threading import Event, Thread
    import time

    from app.core.config import settings
    from app.models import AITaskJob
    from app.services import ai_summary as ai_summary_service
    from app.services import ai_task_jobs as ai_task_job_service

    # 1. Default task job adapter uses interactive user-facing limits (30s timeout, 1 retry).
    default_adapter = ai_task_job_service.get_llm_adapter()
    assert default_adapter.timeout_seconds == settings.ai_interactive_timeout_seconds
    assert default_adapter.max_retries == settings.ai_interactive_max_retries
    assert ai_task_job_service._resolve_heartbeat_interval_seconds() == max(
        5.0, float(settings.ai_batch_stale_job_seconds) / 4.0
    )

    # 2. Heartbeat thread refreshes last_heartbeat_at while task runs so requeue_stale_ai_task_jobs
    #    does not requeue or double-execute a live job whose runtime exceeds the stale threshold.
    ctx = _seed_compare_context(client, auth_headers, session_factory)
    started = Event()
    allow_finish = Event()
    call_count = 0

    class SlowSummaryAdapter:
        def generate_ai_summary_draft(self, payload):
            nonlocal call_count
            call_count += 1
            started.set()
            assert allow_finish.wait(timeout=3.0)
            return NormalizedAISummaryDraft(
                summary_text="Completed once with live heartbeats.",
                provider_used="gemini",
                fallback_used=False,
                error_message=None,
            )

    monkeypatch.setattr(ai_summary_service, "get_llm_adapter", lambda: SlowSummaryAdapter())

    resp = client.post(
        f"/api/v1/compare-runs/{ctx['compare_run_id']}/ai-summary-drafts/jobs",
        headers=auth_headers,
    )
    assert resp.status_code == 202
    job_id = resp.json()["data"]["job_id"]

    results: list[bool] = []

    def run_worker():
        results.append(
            ai_task_job_service.process_next_ai_task_job(
                session_factory,
                heartbeat_interval_seconds=0.05,
            )
        )

    worker_thread = Thread(target=run_worker, daemon=True)
    worker_thread.start()
    try:
        assert started.wait(timeout=2.0)
        with session_factory() as session:
            initial_job = session.get(AITaskJob, job_id)
            assert initial_job is not None
            initial_hb = initial_job.last_heartbeat_at
            assert initial_hb is not None and initial_hb.tzinfo == UTC

        # Sleep past a tiny 0.25s stale threshold; 0.05s heartbeats must keep the job fresh.
        time.sleep(0.35)
        with session_factory() as session:
            requeued = ai_task_job_service.requeue_stale_ai_task_jobs(
                session,
                job_stale_after=timedelta(milliseconds=250),
            )
            session.commit()
            assert requeued == 0
            live_job = session.get(AITaskJob, job_id)
            assert live_job is not None
            assert live_job.status == "running"
            assert live_job.last_heartbeat_at is not None
            assert live_job.last_heartbeat_at.tzinfo == UTC
            assert live_job.last_heartbeat_at > initial_hb
    finally:
        allow_finish.set()
        worker_thread.join(timeout=3.0)

    assert results == [True]
    assert call_count == 1
    final_detail = client.get(f"/api/v1/ai-jobs/{job_id}", headers=auth_headers).json()["data"]
    assert final_detail["status"] == "completed"
    assert final_detail["attempt_count"] == 1
    assert final_detail["result"]["summary_text"] == "Completed once with live heartbeats."

    # Guarded heartbeat helper must never revive a finished or mismatched-attempt job.
    assert (
        ai_task_job_service._touch_task_job_heartbeat(
            session_factory,
            job_id=job_id,
            attempt_count=1,
        )
        is False
    )



