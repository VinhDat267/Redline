from __future__ import annotations

from datetime import timedelta
import json
import logging
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import func, select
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
from app.services.llm_adapter import LLMAdapter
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

logger = logging.getLogger(__name__)


def prefers_async_execution(request: Any, *, async_mode: bool = False) -> bool:
    if async_mode:
        return True
    prefer_header = (request.headers.get("prefer") or "").lower()
    return "respond-async" in prefer_header


def get_llm_adapter() -> LLMAdapter:
    """Return full-resilience background LLMAdapter (60s timeout, 5 retries)."""
    return LLMAdapter()


def _resolve_background_adapter(service_module: Any) -> LLMAdapter:
    # Respect test monkeypatches on either ai_task_jobs.get_llm_adapter or the
    # underlying service's get_llm_adapter; in production use background LLMAdapter().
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
    session.add(job)
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        winning = _get_active_job(
            session,
            task_type=task_type,
            target_type=target_type,
            target_id=target_id,
        )
        if winning is not None:
            return serialize_ai_task_job(winning)
        raise

    return serialize_ai_task_job(job)


def get_ai_task_job_or_404(session: Session, job_id: int) -> AITaskJob:
    job = session.get(AITaskJob, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="AI job not found")
    return job


def get_ai_task_job_detail(session: Session, job_id: int) -> dict[str, object]:
    return serialize_ai_task_job(get_ai_task_job_or_404(session, job_id))


def list_project_ai_task_jobs(
    session: Session,
    project_id: int,
    *,
    status_filter: str | None = None,
    task_type: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[dict[str, object]]:
    stmt = select(AITaskJob).where(AITaskJob.project_id == project_id)
    if status_filter:
        stmt = stmt.where(AITaskJob.status == status_filter)
    if task_type:
        stmt = stmt.where(AITaskJob.task_type == task_type)
    stmt = stmt.order_by(AITaskJob.id.desc())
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
    stmt = select(func.count(AITaskJob.id)).where(AITaskJob.project_id == project_id)
    if status_filter:
        stmt = stmt.where(AITaskJob.status == status_filter)
    if task_type:
        stmt = stmt.where(AITaskJob.task_type == task_type)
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
    cutoff = utcnow() - job_stale_after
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
    for job in stale_jobs:
        job.status = "queued"
        job.started_at = None
        job.completed_at = None
        job.last_heartbeat_at = None
        session.add(job)
    return len(stale_jobs)


def _execute_task(
    session: Session,
    *,
    task_type: str,
    target_id: int,
    requested_by_user_id: int | None,
    payload: dict[str, Any],
) -> dict[str, Any]:
    if task_type == TASK_TYPE_AI_SUMMARY:
        adapter = _resolve_background_adapter(ai_summary_service)
        raw = ai_summary_service.generate_ai_summary_draft(session, target_id, adapter=adapter)
        return CompareRunAISummaryResponse.model_validate(raw).model_dump(mode="json")

    if task_type == TASK_TYPE_AI_REVIEW_DRAFT:
        adapter = _resolve_background_adapter(ai_review_draft_service)
        raw = ai_review_draft_service.generate_change_item_ai_draft(
            session,
            change_item_id=target_id,
            actor_user_id=requested_by_user_id,
            force_regenerate=bool(payload.get("force_regenerate", False)),
            use_rag=bool(payload.get("use_rag", True)),
            adapter=adapter,
        )
        return ChangeItemAIGenerationResultRead.model_validate(raw).model_dump(mode="json")

    if task_type == TASK_TYPE_AI_TRACEABILITY:
        adapter = _resolve_background_adapter(ai_traceability_service)
        raw = ai_traceability_service.suggest_traceability_links(
            session,
            target_id,
            adapter=adapter,
        )
        return TraceabilitySuggestResponse.model_validate(raw).model_dump(mode="json")

    if task_type == TASK_TYPE_REQUIREMENT_CANDIDATES:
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
        )
        return RequirementCandidateGenerationRead.model_validate(raw).model_dump(mode="json")

    raise ValueError(f"Unsupported AI task type: {task_type}")


def process_next_ai_task_job(session_factory: sessionmaker) -> bool:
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
            "payload": json.loads(job.payload_json) if job.payload_json else {},
        }
        session.commit()

    final_status = "completed"
    serialized_result: dict[str, Any] | None = None
    error_message: str | None = None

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
    except Exception as exc:
        logger.exception("AI task job %s (%s) failed during execution.", job_id, job_ctx["task_type"])
        final_status = "failed"
        error_message = _sanitize_error_message(
            exc,
            default_message="AI background job failed due to an internal error.",
        )

    with session_factory() as session:
        job = session.get(AITaskJob, job_id)
        if job is not None:
            now = utcnow()
            job.status = final_status
            job.result_json = json.dumps(serialized_result) if serialized_result is not None else None
            job.error_message = error_message
            job.completed_at = now
            job.last_heartbeat_at = now
            session.add(job)
            session.commit()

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
