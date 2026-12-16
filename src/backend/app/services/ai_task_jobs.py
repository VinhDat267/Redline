from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
import json
import logging
from threading import Event, Thread
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings
from app.models import AITaskJob, DocumentVersion
from app.models.mixins import utcnow
from app.schemas.compare import (
    ChangeItemAIGenerationResultRead,
    CompareRunAISummaryResponse,
    TraceabilitySuggestResponse,
)
from app.schemas.requirement_candidate import RequirementCandidateGenerationRead
from app.services import ai_review_drafts as ai_review_draft_service
from app.services import ai_summary as ai_summary_service
from app.services import ai_traceability as ai_traceability_service
from app.services import requirement_candidates as requirement_candidate_service
from app.services.llm_adapter import LLMAdapter, create_interactive_llm_adapter
from app.services.project_events import (
    EVENT_AI_TASK_JOB_UPDATED,
    ProjectEvent,
    get_event_broker,
)


TASK_TYPE_AI_SUMMARY = "ai_summary"
TASK_TYPE_AI_REVIEW_DRAFT = "ai_review_draft"
TASK_TYPE_AI_TRACEABILITY = "ai_traceability_suggest"
TASK_TYPE_REQUIREMENT_CANDIDATES = "ai_requirement_candidates"

TARGET_TYPE_COMPARE_RUN = "compare_run"
TARGET_TYPE_CHANGE_ITEM = "change_item"
TARGET_TYPE_DOCUMENT_VERSION = "document_version"

ACTIVE_JOB_STATUSES = {"queued", "running"}
MAX_AI_TASK_JOB_ATTEMPTS = 3

logger = logging.getLogger(__name__)


def prefers_async_execution(request: Any, *, async_mode: bool = False) -> bool:
    if async_mode:
        return True
    prefer_header = (request.headers.get("prefer") or "").lower()
    if "respond-async" not in prefer_header:
        return False
    # Only queue via the Prefer header when a background worker is actually running;
    # otherwise execute synchronously so worker-disabled environments never hang.
    app = getattr(request, "app", None)
    state = getattr(app, "state", None)
    return getattr(state, "ai_batch_worker", None) is not None


def get_llm_adapter() -> LLMAdapter:
    """Return interactive-limit LLMAdapter for UI-initiated background task jobs."""
    return create_interactive_llm_adapter()


def _resolve_background_adapter(service_module: Any) -> LLMAdapter:
    # Respect test monkeypatches on either ai_task_jobs.get_llm_adapter or the
    # underlying service's get_llm_adapter; otherwise use interactive limits.
    if getattr(get_llm_adapter, "__module__", None) != __name__:
        return get_llm_adapter()
    service_fn = getattr(service_module, "get_llm_adapter", None)
    if service_fn is not None and getattr(service_fn, "__module__", None) != service_module.__name__:
        return service_fn()
    return get_llm_adapter()


def _sanitize_error_message(exc: Exception, *, default_message: str) -> str:
    if isinstance(exc, HTTPException) and isinstance(exc.detail, str) and exc.detail.strip():
        return exc.detail.strip()[:500]
    return default_message


def _extract_soft_error_message(serialized_result: dict[str, Any] | None) -> str | None:
    if not isinstance(serialized_result, dict):
        return None
    direct_error = serialized_result.get("error_message")
    if isinstance(direct_error, str) and direct_error.strip():
        return direct_error.strip()[:500]
    review_draft = serialized_result.get("ai_review_draft")
    if isinstance(review_draft, dict):
        draft_error = review_draft.get("error_message")
        if isinstance(draft_error, str) and draft_error.strip():
            return draft_error.strip()[:500]
        if review_draft.get("generation_status") == "failed":
            return "AI review draft generation failed."
    return None


def serialize_ai_task_job(job: AITaskJob) -> dict[str, object]:
    parsed_result: dict[str, Any] | None = None
    if job.result_json:
        try:
            loaded = json.loads(job.result_json)
            if isinstance(loaded, dict):
                parsed_result = loaded
        except json.JSONDecodeError:
            parsed_result = None

    return {
        "job_id": job.id,
        "project_id": job.project_id,
        "task_type": job.task_type,
        "target_type": job.target_type,
        "target_id": job.target_id,
        "status": job.status,
        "active": job.status in ACTIVE_JOB_STATUSES,
        "attempt_count": job.attempt_count,
        "result": parsed_result,
        "error_message": job.error_message,
        "started_at": job.started_at,
        "completed_at": job.completed_at,
        "created_at": job.created_at,
        "updated_at": job.updated_at,
    }


def _get_active_job(
    session: Session,
    *,
    task_type: str,
    target_type: str,
    target_id: int,
) -> AITaskJob | None:
    return session.scalar(
        select(AITaskJob)
        .where(
            AITaskJob.task_type == task_type,
            AITaskJob.target_type == target_type,
            AITaskJob.target_id == target_id,
            AITaskJob.status.in_(ACTIVE_JOB_STATUSES),
        )
        .order_by(AITaskJob.id.desc())
    )


def _maybe_upgrade_queued_payload(job: AITaskJob, incoming_payload: dict[str, Any] | None) -> bool:
    if job.status != "queued" or not incoming_payload:
        return False
    try:
        current_payload = json.loads(job.payload_json) if job.payload_json else {}
    except json.JSONDecodeError:
        current_payload = {}
    if not isinstance(current_payload, dict):
        current_payload = {}

    if incoming_payload.get("force_regenerate") is True and not current_payload.get("force_regenerate"):
        current_payload["force_regenerate"] = True
        job.payload_json = json.dumps(current_payload)
        return True
    return False


def enqueue_ai_task_job(
    session: Session,
    *,
    project_id: int,
    task_type: str,
    target_type: str,
    target_id: int,
    requested_by_user_id: int | None,
    payload: dict[str, Any] | None = None,
) -> dict[str, object]:
    existing = _get_active_job(
        session,
        task_type=task_type,
        target_type=target_type,
        target_id=target_id,
    )
    if existing is not None:
        if _maybe_upgrade_queued_payload(existing, payload):
            session.add(existing)
            session.flush()
        return serialize_ai_task_job(existing)

    job = AITaskJob(
        project_id=project_id,
        task_type=task_type,
        target_type=target_type,
        target_id=target_id,
        status="queued",
        payload_json=json.dumps(payload or {}),
        requested_by_user_id=requested_by_user_id,
        attempt_count=0,
    )
    try:
        with session.begin_nested():
            session.add(job)
            session.flush()
    except IntegrityError:
        winning = _get_active_job(
            session,
            task_type=task_type,
            target_type=target_type,
            target_id=target_id,
        )
        if winning is not None:
            if _maybe_upgrade_queued_payload(winning, payload):
                session.add(winning)
                session.flush()
            return serialize_ai_task_job(winning)
        raise

    return serialize_ai_task_job(job)


def enqueue_or_reuse_and_wake(
    session: Session,
    request: Any,
    *,
    project_id: int,
    task_type: str,
    target_type: str,
    target_id: int,
    requested_by_user_id: int | None,
    payload: dict[str, Any] | None = None,
    enforce_rate_limit: Callable[[], None] | None = None,
) -> dict[str, object]:
    """Return an active job without burning rate-limit quota, or rate-limit, enqueue, commit, and wake worker."""
    existing = _get_active_job(
        session,
        task_type=task_type,
        target_type=target_type,
        target_id=target_id,
    )
    if existing is not None:
        if _maybe_upgrade_queued_payload(existing, payload):
            session.add(existing)
            session.commit()
        result = serialize_ai_task_job(existing)
    else:
        if enforce_rate_limit is not None:
            enforce_rate_limit()
        result = enqueue_ai_task_job(
            session,
            project_id=project_id,
            task_type=task_type,
            target_type=target_type,
            target_id=target_id,
            requested_by_user_id=requested_by_user_id,
            payload=payload,
        )
        session.commit()

    worker = getattr(getattr(request, "app", None), "state", None)
    worker_instance = getattr(worker, "ai_batch_worker", None)
    if worker_instance is not None:
        worker_instance.wake()
    return result


def get_ai_task_job_or_404(session: Session, job_id: int) -> AITaskJob:
    job = session.get(AITaskJob, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="AI job not found")
    return job


def get_ai_task_job_detail(session: Session, job_id: int) -> dict[str, object]:
    return serialize_ai_task_job(get_ai_task_job_or_404(session, job_id))


def _apply_project_job_filters(
    stmt: Any,
    project_id: int,
    *,
    status_filter: str | None = None,
    task_type: str | None = None,
) -> Any:
    stmt = stmt.where(AITaskJob.project_id == project_id)
    if status_filter:
        stmt = stmt.where(AITaskJob.status == status_filter)
    if task_type:
        stmt = stmt.where(AITaskJob.task_type == task_type)
    return stmt


def list_project_ai_task_jobs(
    session: Session,
    project_id: int,
    *,
    status_filter: str | None = None,
    task_type: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[dict[str, object]]:
    stmt = _apply_project_job_filters(
        select(AITaskJob),
        project_id,
        status_filter=status_filter,
        task_type=task_type,
    ).order_by(AITaskJob.id.desc())
    if offset:
        stmt = stmt.offset(offset)
    if limit is not None:
        stmt = stmt.limit(limit)
    return [serialize_ai_task_job(job) for job in session.scalars(stmt)]


def count_project_ai_task_jobs(
    session: Session,
    project_id: int,
    *,
    status_filter: str | None = None,
    task_type: str | None = None,
) -> int:
    stmt = _apply_project_job_filters(
        select(func.count(AITaskJob.id)),
        project_id,
        status_filter=status_filter,
        task_type=task_type,
    )
    return int(session.scalar(stmt) or 0)


def _queued_task_job_claim_statement():
    return (
        select(AITaskJob.id)
        .where(AITaskJob.status == "queued")
        .order_by(AITaskJob.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    )


def requeue_stale_ai_task_jobs(
    session: Session,
    *,
    job_stale_after: timedelta,
) -> int:
    now = utcnow()
    cutoff = now - job_stale_after
    stale_jobs = list(
        session.scalars(
            select(AITaskJob)
            .where(AITaskJob.status == "running")
            .where(
                (AITaskJob.last_heartbeat_at.is_(None))
                | (AITaskJob.last_heartbeat_at < cutoff)
            )
            .order_by(AITaskJob.id)
            .with_for_update(skip_locked=True)
        )
    )
    requeued = 0
    for job in stale_jobs:
        if job.attempt_count >= MAX_AI_TASK_JOB_ATTEMPTS:
            job.status = "failed"
            job.error_message = "AI background job exceeded maximum retry attempts."
            job.completed_at = now
            job.last_heartbeat_at = now
        else:
            job.status = "queued"
            job.started_at = None
            job.completed_at = None
            job.last_heartbeat_at = None
            requeued += 1
        session.add(job)
    return requeued


def _execute_ai_summary(
    session: Session,
    *,
    target_id: int,
    requested_by_user_id: int | None,
    payload: dict[str, Any],
) -> dict[str, Any]:
    adapter = _resolve_background_adapter(ai_summary_service)
    raw = ai_summary_service.generate_ai_summary_draft(
        session,
        target_id,
        adapter=adapter,
        release_session_before_llm=True,
    )
    return CompareRunAISummaryResponse.model_validate(raw).model_dump(mode="json")


def _execute_ai_review_draft(
    session: Session,
    *,
    target_id: int,
    requested_by_user_id: int | None,
    payload: dict[str, Any],
) -> dict[str, Any]:
    adapter = _resolve_background_adapter(ai_review_draft_service)
    raw = ai_review_draft_service.generate_change_item_ai_draft(
        session,
        change_item_id=target_id,
        actor_user_id=requested_by_user_id,
        force_regenerate=bool(payload.get("force_regenerate", False)),
        use_rag=bool(payload.get("use_rag", True)),
        adapter=adapter,
        release_session_before_llm=True,
    )
    return ChangeItemAIGenerationResultRead.model_validate(raw).model_dump(mode="json")


def _execute_ai_traceability(
    session: Session,
    *,
    target_id: int,
    requested_by_user_id: int | None,
    payload: dict[str, Any],
) -> dict[str, Any]:
    adapter = _resolve_background_adapter(ai_traceability_service)
    raw = ai_traceability_service.suggest_traceability_links(
        session,
        target_id,
        adapter=adapter,
        release_session_before_llm=True,
    )
    return TraceabilitySuggestResponse.model_validate(raw).model_dump(mode="json")


def _execute_requirement_candidates(
    session: Session,
    *,
    target_id: int,
    requested_by_user_id: int | None,
    payload: dict[str, Any],
) -> dict[str, Any]:
    version = session.get(DocumentVersion, target_id)
    if version is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document version not found",
        )
    adapter = _resolve_background_adapter(requirement_candidate_service)
    raw = requirement_candidate_service.generate_requirement_candidates(
        session,
        version,
        force_regenerate=bool(payload.get("force_regenerate", False)),
        adapter=adapter,
        release_session_before_llm=True,
    )
    return RequirementCandidateGenerationRead.model_validate(raw).model_dump(mode="json")


_TASK_HANDLERS: dict[str, Callable[..., dict[str, Any]]] = {
    TASK_TYPE_AI_SUMMARY: _execute_ai_summary,
    TASK_TYPE_AI_REVIEW_DRAFT: _execute_ai_review_draft,
    TASK_TYPE_AI_TRACEABILITY: _execute_ai_traceability,
    TASK_TYPE_REQUIREMENT_CANDIDATES: _execute_requirement_candidates,
}


def _execute_task(
    session: Session,
    *,
    task_type: str,
    target_id: int,
    requested_by_user_id: int | None,
    payload: dict[str, Any],
) -> dict[str, Any]:
    handler = _TASK_HANDLERS.get(task_type)
    if handler is None:
        raise ValueError(f"Unsupported AI task type: {task_type}")
    return handler(
        session,
        target_id=target_id,
        requested_by_user_id=requested_by_user_id,
        payload=payload,
    )


def _resolve_heartbeat_interval_seconds(heartbeat_interval_seconds: float | None = None) -> float:
    if heartbeat_interval_seconds is not None:
        return max(0.01, float(heartbeat_interval_seconds))
    return max(5.0, float(settings.ai_batch_stale_job_seconds) / 4.0)


def _touch_task_job_heartbeat(
    session_factory: sessionmaker,
    *,
    job_id: int,
    attempt_count: int,
) -> bool:
    with session_factory() as hb_session:
        result = hb_session.execute(
            update(AITaskJob)
            .where(
                AITaskJob.id == job_id,
                AITaskJob.status == "running",
                AITaskJob.attempt_count == attempt_count,
            )
            .values(last_heartbeat_at=utcnow())
        )
        hb_session.commit()
        return (result.rowcount or 0) > 0


def process_next_ai_task_job(
    session_factory: sessionmaker,
    *,
    heartbeat_interval_seconds: float | None = None,
) -> bool:
    with session_factory() as session:
        requeue_stale_ai_task_jobs(
            session,
            job_stale_after=timedelta(seconds=settings.ai_batch_stale_job_seconds),
        )
        job_id = session.scalar(_queued_task_job_claim_statement())
        if job_id is None:
            session.commit()
            return False

        job = session.get(AITaskJob, job_id)
        if job is None:
            session.commit()
            return False

        now = utcnow()
        job.status = "running"
        job.attempt_count += 1
        job.started_at = job.started_at or now
        job.last_heartbeat_at = now
        session.add(job)
        job_ctx = {
            "job_id": job.id,
            "project_id": job.project_id,
            "task_type": job.task_type,
            "target_type": job.target_type,
            "target_id": job.target_id,
            "requested_by_user_id": job.requested_by_user_id,
            "attempt_count": job.attempt_count,
            "payload": json.loads(job.payload_json) if job.payload_json else {},
        }
        session.commit()

    final_status = "completed"
    serialized_result: dict[str, Any] | None = None
    error_message: str | None = None

    hb_interval = _resolve_heartbeat_interval_seconds(heartbeat_interval_seconds)
    heartbeat_stop = Event()
    claimed_attempt = int(job_ctx["attempt_count"])

    def _heartbeat_loop() -> None:
        while not heartbeat_stop.wait(timeout=hb_interval):
            try:
                still_owned = _touch_task_job_heartbeat(
                    session_factory,
                    job_id=job_id,
                    attempt_count=claimed_attempt,
                )
            except Exception:
                logger.warning("Failed to refresh heartbeat for AI task job %s.", job_id, exc_info=True)
                continue
            if not still_owned:
                return

    heartbeat_thread = Thread(
        target=_heartbeat_loop,
        name=f"redline-ai-task-hb-{job_id}",
        daemon=True,
    )
    heartbeat_thread.start()
    try:
        with session_factory() as exec_session:
            serialized_result = _execute_task(
                exec_session,
                task_type=str(job_ctx["task_type"]),
                target_id=int(job_ctx["target_id"]),
                requested_by_user_id=job_ctx["requested_by_user_id"],
                payload=dict(job_ctx["payload"]),
            )
            exec_session.commit()
        error_message = _extract_soft_error_message(serialized_result)
    except Exception as exc:
        logger.exception("AI task job %s (%s) failed during execution.", job_id, job_ctx["task_type"])
        final_status = "failed"
        error_message = _sanitize_error_message(
            exc,
            default_message="AI background job failed due to an internal error.",
        )
    finally:
        heartbeat_stop.set()
        heartbeat_thread.join(timeout=2.0)

    committed = False
    with session_factory() as session:
        job = session.get(AITaskJob, job_id)
        if job is not None and job.status == "running" and job.attempt_count == claimed_attempt:
            now = utcnow()
            job.status = final_status
            job.result_json = json.dumps(serialized_result) if serialized_result is not None else None
            job.error_message = error_message
            job.completed_at = now
            job.last_heartbeat_at = now
            session.add(job)
            session.commit()
            committed = True

    if committed:
        get_event_broker().publish(
            ProjectEvent(
                event_type=EVENT_AI_TASK_JOB_UPDATED,
                project_id=int(job_ctx["project_id"]),
                data={
                    "job_id": job_id,
                    "task_type": job_ctx["task_type"],
                    "target_type": job_ctx["target_type"],
                    "target_id": job_ctx["target_id"],
                    "status": final_status,
                },
                actor_user_id=job_ctx["requested_by_user_id"],
            )
        )
    return True
