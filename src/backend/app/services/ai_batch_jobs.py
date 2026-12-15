from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload, sessionmaker

from app.core.config import settings
from app.models import AIBatchJob, AIBatchJobItem, ChangeItem, CompareRun
from app.models.mixins import utcnow
from app.services import compare as compare_service
from app.services import ai_review_drafts
from app.services.llm_adapter import LLMAdapter


ACTIVE_JOB_STATUSES = {"queued", "running"}
TERMINAL_ITEM_STATUSES = {"generated", "failed", "skipped"}
logger = logging.getLogger(__name__)


def _sanitize_batch_error_message(exc: Exception, *, default_message: str) -> str:
    if isinstance(exc, HTTPException) and isinstance(exc.detail, str) and exc.detail.strip():
        return exc.detail.strip()[:255]
    return default_message


def get_llm_adapter() -> LLMAdapter:
    return LLMAdapter()


def create_compare_run_ai_batch_job(
    session: Session,
    *,
    compare_run_id: int,
    actor_user_id: int | None,
    force_regenerate: bool,
    use_rag: bool = True,
    change_item_ids: list[int] | None = None,
) -> dict[str, object]:
    compare_run = session.get(CompareRun, compare_run_id)
    if compare_run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Compare run not found")
    compare_service.ensure_compare_run_is_current(session, compare_run)

    existing_job = _get_active_ai_batch_job(session, compare_run_id)
    if existing_job is not None:
        return serialize_job(existing_job, active=True)

    selected_change_items = _load_selected_change_items(session, compare_run_id, change_item_ids)
    if not selected_change_items:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Compare run does not contain change items for AI generation",
        )

    # AI review is a helper layer. Keep compare truth complete, but cap each
    # provider job so very large compares do not exhaust quota or stall review.
    max_items = settings.ai_review_max_items_per_job
    if max_items > 0 and len(selected_change_items) > max_items:
        selected_change_items.sort(
            key=lambda ci: _ai_review_priority_key(ci, force_regenerate=force_regenerate)
        )
        selected_change_items = selected_change_items[:max_items]

    job = AIBatchJob(
        compare_run_id=compare_run_id,
        job_type="generate_ai_review_drafts",
        status="queued",
        requested_count=len(selected_change_items),
        processed_count=0,
        generated_count=0,
        failed_count=0,
        force_regenerate=force_regenerate,
        use_rag=use_rag,
        requested_by_user_id=actor_user_id,
    )
    session.add(job)
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        winning_job = _get_active_ai_batch_job(session, compare_run_id)
        if winning_job is not None:
            return serialize_job(winning_job, active=True)
        raise

    for change_item in selected_change_items:
        session.add(
            AIBatchJobItem(
                job_id=job.id,
                change_item_id=change_item.id,
                status="queued",
                attempt_count=0,
            )
        )

    session.flush()
    return serialize_job(job, active=True)


def get_ai_batch_job_detail(session: Session, job_id: int) -> dict[str, object]:
    job = session.get(AIBatchJob, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="AI batch job not found")
    return serialize_job(job, active=job.status in ACTIVE_JOB_STATUSES)


def list_ai_batch_job_items(
    session: Session,
    job_id: int,
    *,
    limit: int | None = None,
    offset: int = 0,
) -> list[dict[str, object]]:
    job = session.get(AIBatchJob, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="AI batch job not found")

    stmt = (
        select(AIBatchJobItem)
        .where(AIBatchJobItem.job_id == job_id)
        .order_by(AIBatchJobItem.id)
    )
    if offset:
        stmt = stmt.offset(offset)
    if limit is not None:
        stmt = stmt.limit(limit)
    items = list(session.scalars(stmt))
    return [
        {
            "job_item_id": item.id,
            "change_item_id": item.change_item_id,
            "status": item.status,
            "provider_used": item.provider_used,
            "fallback_used": item.fallback_used,
            "error_message": item.error_message,
            "attempt_count": item.attempt_count,
            "started_at": item.started_at,
            "completed_at": item.completed_at,
        }
        for item in items
    ]


def count_ai_batch_job_items(session: Session, job_id: int) -> int:
    job = session.get(AIBatchJob, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="AI batch job not found")
    return int(
        session.scalar(
            select(func.count(AIBatchJobItem.id)).where(AIBatchJobItem.job_id == job_id)
        )
        or 0
    )


def get_active_ai_batch_job_summary(session: Session, compare_run_id: int) -> dict[str, object] | None:
    job = _get_active_ai_batch_job(session, compare_run_id)
    if job is None:
        return None
    return serialize_job(job, active=True)


def get_latest_ai_batch_job_summary(session: Session, compare_run_id: int) -> dict[str, object] | None:
    job = session.scalar(
        select(AIBatchJob)
        .where(AIBatchJob.compare_run_id == compare_run_id)
        .order_by(AIBatchJob.id.desc())
    )
    if job is None:
        return None
    return serialize_job(job, active=job.status in ACTIVE_JOB_STATUSES)


def _queued_job_claim_statement():
    return (
        select(AIBatchJob.id)
        .where(AIBatchJob.status == "queued")
        .order_by(AIBatchJob.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    )


def process_next_ai_batch_job(
    session_factory: sessionmaker,
    *,
    concurrency: int | None = None,
) -> bool:

    with session_factory() as session:
        requeue_stale_ai_batch_jobs(
            session,
            item_stale_after=timedelta(seconds=settings.ai_batch_stale_item_seconds),
            job_stale_after=timedelta(seconds=settings.ai_batch_stale_job_seconds),
        )
        job_id = session.scalar(_queued_job_claim_statement())
        if job_id is None:
            session.commit()
            return False

        job = session.get(AIBatchJob, job_id)
        if job is None:
            session.commit()
            return False

        now = utcnow()
        job.status = "running"
        job.started_at = job.started_at or now
        job.last_heartbeat_at = now
        session.add(job)
        session.commit()

    adapter = get_llm_adapter()

    with session_factory() as session:
        job = session.get(AIBatchJob, job_id)
        if job is None:
            return False
        item_ids = list(
            session.scalars(
                select(AIBatchJobItem.id)
                .where(AIBatchJobItem.job_id == job_id)
                .where(AIBatchJobItem.status.notin_(TERMINAL_ITEM_STATUSES))
                .order_by(AIBatchJobItem.id)
            )
        )

    try:
        if item_ids:
            if settings.ai_review_batch_max_chars > 0:
                with session_factory() as budget_session:
                    item_batches = _chunked_by_budget(
                        item_ids, budget_session,
                        max_chars=settings.ai_review_batch_max_chars,
                        max_items=settings.ai_review_batch_size,
                    )
            else:
                item_batches = list(_chunked(item_ids, settings.ai_review_batch_size))
            effective_concurrency = max(1, concurrency or 1)

            if effective_concurrency == 1:
                for batch_index, item_batch in enumerate(item_batches):
                    if batch_index > 0:
                        time.sleep(settings.ai_batch_inter_item_delay)
                    _process_batch_job_items(session_factory, item_batch, adapter=adapter)
            else:
                def _run_batch(batch_tuple):
                    idx, items = batch_tuple
                    if idx > 0:
                        time.sleep(settings.ai_batch_inter_item_delay * (idx % effective_concurrency))
                    _process_batch_job_items(session_factory, items, adapter=adapter)

                with ThreadPoolExecutor(max_workers=effective_concurrency) as pool:
                    futures = [pool.submit(_run_batch, (i, b)) for i, b in enumerate(item_batches)]
                    for future in as_completed(futures):
                        future.result()

        with session_factory() as session:
            _update_job_progress_locked(
                session,
                job_id,
                now=utcnow(),
                finalize_when_no_active_items=True,
            )
            session.commit()
    except Exception as exc:
        logger.exception("AI batch job %s failed during execution.", job_id)
        with session_factory() as session:
            job = session.scalar(
                select(AIBatchJob)
                .where(AIBatchJob.id == job_id)
                .with_for_update()
            )
            if job is not None:
                now = utcnow()
                job.status = "failed"
                job.error_message = _sanitize_batch_error_message(
                    exc,
                    default_message="AI batch job failed due to an internal error.",
                )
                job.completed_at = now
                job.last_heartbeat_at = now
                session.add(job)
                session.commit()
        raise

    return True


def requeue_stale_ai_batch_jobs(
    session: Session,
    *,
    item_stale_after: timedelta,
    job_stale_after: timedelta,
) -> int:
    now = utcnow()
    stale_item_cutoff = now - item_stale_after
    stale_job_cutoff = now - job_stale_after

    stale_jobs = list(
        session.scalars(
            select(AIBatchJob)
            .where(AIBatchJob.status == "running")
            .where(
                (AIBatchJob.last_heartbeat_at.is_(None)) | (AIBatchJob.last_heartbeat_at < stale_job_cutoff)
            )
            .order_by(AIBatchJob.id)
            .with_for_update(skip_locked=True)
        )
    )

    if not stale_jobs:
        return 0

    stale_job_ids = [job.id for job in stale_jobs]
    stale_items = list(
        session.scalars(
            select(AIBatchJobItem)
            .where(AIBatchJobItem.job_id.in_(stale_job_ids))
            .where(AIBatchJobItem.status == "running")
            .where(
                (AIBatchJobItem.last_heartbeat_at.is_(None))
                | (AIBatchJobItem.last_heartbeat_at < stale_item_cutoff)
            )
            .order_by(AIBatchJobItem.id)
            .with_for_update(skip_locked=True)
        )
    )

    for item in stale_items:
        item.status = "queued"
        item.started_at = None
        item.completed_at = None
        item.last_heartbeat_at = None
        session.add(item)

    for job in stale_jobs:
        job.status = "queued"
        job.started_at = None
        job.completed_at = None
        job.last_heartbeat_at = None
        session.add(job)

    return len(stale_jobs)


def _chunked(item_ids: list[int], batch_size: int) -> list[list[int]]:
    safe_batch_size = max(int(batch_size or 1), 1)
    return [
        item_ids[start_index : start_index + safe_batch_size]
        for start_index in range(0, len(item_ids), safe_batch_size)
    ]


def _load_selected_change_items(
    session: Session,
    compare_run_id: int,
    change_item_ids: list[int] | None,
) -> list[ChangeItem]:
    statement = (
        select(ChangeItem)
        .where(ChangeItem.compare_run_id == compare_run_id)
        .options(joinedload(ChangeItem.ai_review_draft))
        .order_by(ChangeItem.id)
    )
    if change_item_ids:
        unique_ids = sorted(set(change_item_ids))
        statement = statement.where(ChangeItem.id.in_(unique_ids))
    change_items = list(session.scalars(statement))
    if not change_items and change_item_ids:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Change items not found for compare run")
    if change_item_ids and len(change_items) != len(set(change_item_ids)):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Change items not found for compare run")
    return change_items


def _estimate_item_chars(change_item: ChangeItem) -> int:
    """Estimate character count for a change item's AI review payload."""
    return (
        len(change_item.old_content or "")
        + len(change_item.new_content or "")
        + len(change_item.section_title or "")
        + 200  # overhead for prompt template
    )


def _chunked_by_budget(
    item_ids: list[int],
    session: Session,
    *,
    max_chars: int,
    max_items: int,
) -> list[list[int]]:
    """Chunk job items by ChangeItem character budget, with max_items as hard cap per batch."""
    if not item_ids:
        return []
    safe_max_items = max(int(max_items or 1), 1)
    if max_chars <= 0:
        return list(_chunked(item_ids, safe_max_items))

    change_items_by_job_item_id: dict[int, ChangeItem] = {}
    rows = session.execute(
        select(AIBatchJobItem.id, ChangeItem)
        .join(ChangeItem, ChangeItem.id == AIBatchJobItem.change_item_id)
        .where(AIBatchJobItem.id.in_(item_ids))
    ).all()
    for job_item_id, change_item in rows:
        change_items_by_job_item_id[job_item_id] = change_item

    batches: list[list[int]] = []
    current_batch: list[int] = []
    current_chars = 0
    for item_id in item_ids:
        ci = change_items_by_job_item_id.get(item_id)
        chars = _estimate_item_chars(ci) if ci else 500
        if current_batch and (current_chars + chars > max_chars or len(current_batch) >= safe_max_items):
            batches.append(current_batch)
            current_batch = []
            current_chars = 0
        current_batch.append(item_id)
        current_chars += chars
    if current_batch:
        batches.append(current_batch)
    return batches


def _ai_review_priority_key(change_item: ChangeItem, *, force_regenerate: bool) -> tuple[int, int, int]:
    generated_draft = (
        change_item.ai_review_draft is not None
        and change_item.ai_review_draft.generation_status == "generated"
    )
    existing_priority = 0 if force_regenerate or not generated_draft else 1
    type_priority = {"modified": 0, "added": 1, "removed": 2}
    return (existing_priority, type_priority.get(change_item.change_type, 3), change_item.id)


def _process_batch_job_items(
    session_factory: sessionmaker,
    job_item_ids: list[int],
    *,
    adapter: LLMAdapter,
) -> None:
    if not job_item_ids:
        return

    with session_factory() as session:
        job_items = _load_active_job_items(session, job_item_ids)
        if not job_items:
            return

        now = utcnow()
        active_job_item_ids = [job_item.id for job_item in job_items]
        for job_item in job_items:
            job_item.status = "running"
            job_item.attempt_count += 1
            job_item.started_at = job_item.started_at or now
            job_item.last_heartbeat_at = now
            session.add(job_item)

        job = session.scalar(
            select(AIBatchJob)
            .where(AIBatchJob.id == job_items[0].job_id)
            .with_for_update()
        )
        if job is None:
            session.commit()
            return

        job.last_heartbeat_at = now
        session.add(job)
        job_context = {
            "job_id": job.id,
            "requested_by_user_id": job.requested_by_user_id,
            "force_regenerate": job.force_regenerate,
            "use_rag": job.use_rag,
        }
        change_item_ids = [job_item.change_item_id for job_item in job_items]
        session.commit()

    try:
        item_results = _generate_batch_item_results(
            session_factory,
            change_item_ids,
            actor_user_id=job_context["requested_by_user_id"],
            force_regenerate=bool(job_context["force_regenerate"]),
            use_rag=bool(job_context["use_rag"]),
            adapter=adapter,
        )
    except Exception as exc:
        logger.exception(
            "AI batch job %s failed while processing job items %s.",
            job_context["job_id"],
            active_job_item_ids,
        )
        sanitized_error = _sanitize_batch_error_message(
            exc,
            default_message="AI batch item generation failed due to an internal error.",
        )
        item_results = {
            change_item_id: {
                "status": "failed",
                "provider_used": None,
                "fallback_used": False,
                "error_message": sanitized_error,
            }
            for change_item_id in change_item_ids
        }

    with session_factory() as session:
        job_items = _load_job_items(session, active_job_item_ids)
        now = utcnow()
        for job_item in job_items:
            if job_item.status in TERMINAL_ITEM_STATUSES:
                continue
            result = item_results.get(
                job_item.change_item_id,
                {
                    "status": "failed",
                    "provider_used": None,
                    "fallback_used": False,
                    "error_message": "AI batch item did not return a result.",
                },
            )
            job_item.status = str(result["status"])
            job_item.provider_used = result["provider_used"]
            job_item.fallback_used = bool(result["fallback_used"])
            job_item.error_message = result["error_message"]
            job_item.completed_at = now
            job_item.last_heartbeat_at = now
            session.add(job_item)

        _update_job_progress_locked(
            session,
            int(job_context["job_id"]),
            now=now,
            finalize_when_no_active_items=False,
        )

        session.commit()


def _update_job_progress_locked(
    session: Session,
    job_id: int,
    *,
    now: datetime,
    finalize_when_no_active_items: bool,
) -> None:
    job = session.scalar(
        select(AIBatchJob)
        .where(AIBatchJob.id == job_id)
        .with_for_update()
    )
    if job is None:
        return
    _refresh_job_progress(session, job)
    job.last_heartbeat_at = now
    if job.status not in ACTIVE_JOB_STATUSES:
        session.add(job)
        return

    has_active_items = True
    if finalize_when_no_active_items:
        remaining_active_item_id = session.scalar(
            select(AIBatchJobItem.id)
            .where(
                AIBatchJobItem.job_id == job.id,
                AIBatchJobItem.status.notin_(TERMINAL_ITEM_STATUSES),
            )
            .limit(1)
        )
        has_active_items = remaining_active_item_id is not None

    if job.processed_count >= job.requested_count or not has_active_items:
        job.completed_at = job.completed_at or now
        if job.failed_count > 0 or job.processed_count < job.requested_count:
            job.status = "completed_with_failures"
        else:
            job.status = "completed"
    else:
        job.status = "running"
    session.add(job)


def _load_active_job_items(session: Session, job_item_ids: list[int]) -> list[AIBatchJobItem]:
    return [
        item
        for item in _load_job_items(session, job_item_ids)
        if item.status not in TERMINAL_ITEM_STATUSES
    ]


def _load_job_items(session: Session, job_item_ids: list[int]) -> list[AIBatchJobItem]:
    return list(
        session.scalars(
            select(AIBatchJobItem)
            .where(AIBatchJobItem.id.in_(job_item_ids))
            .order_by(AIBatchJobItem.id)
        )
    )


def _generate_batch_item_results(
    session_factory: sessionmaker,
    change_item_ids: list[int],
    *,
    actor_user_id: int | None,
    force_regenerate: bool,
    use_rag: bool,
    adapter: LLMAdapter,
) -> dict[int, dict[str, object]]:
    with session_factory() as session:
        draft_results = ai_review_drafts.generate_change_item_ai_draft_records_batch(
            session,
            change_item_ids=change_item_ids,
            actor_user_id=actor_user_id,
            force_regenerate=force_regenerate,
            use_rag=use_rag,
            adapter=adapter,
        )

        item_results: dict[int, dict[str, object]] = {}
        for change_item_id, draft, skipped in draft_results:
            item_results[change_item_id] = {
                "status": "skipped" if skipped else draft.generation_status,
                "provider_used": draft.provider_used,
                "fallback_used": draft.fallback_used,
                "error_message": draft.error_message,
            }
        session.commit()
        return item_results


def _process_batch_job_item(
    session_factory: sessionmaker,
    job_item_id: int,
    *,
    adapter: LLMAdapter,
) -> None:
    _process_batch_job_items(session_factory, [job_item_id], adapter=adapter)


def _refresh_job_progress(session: Session, job: AIBatchJob) -> None:
    items = list(session.scalars(select(AIBatchJobItem).where(AIBatchJobItem.job_id == job.id)))
    job.processed_count = sum(1 for item in items if item.status in TERMINAL_ITEM_STATUSES)
    job.generated_count = sum(1 for item in items if item.status == "generated")
    job.failed_count = sum(1 for item in items if item.status == "failed")


def serialize_job(job: AIBatchJob, *, active: bool) -> dict[str, object]:
    return {
        "job_id": job.id,
        "compare_run_id": job.compare_run_id,
        "status": job.status,
        "requested_count": job.requested_count,
        "processed_count": job.processed_count,
        "generated_count": job.generated_count,
        "failed_count": job.failed_count,
        "force_regenerate": job.force_regenerate,
        "use_rag": job.use_rag,
        "active": active,
        "started_at": job.started_at,
        "completed_at": job.completed_at,
        "error_message": job.error_message,
    }


def _get_active_ai_batch_job(session: Session, compare_run_id: int) -> AIBatchJob | None:
    return session.scalar(
        select(AIBatchJob)
        .where(AIBatchJob.compare_run_id == compare_run_id, AIBatchJob.status.in_(ACTIVE_JOB_STATUSES))
        .order_by(AIBatchJob.id.desc())
    )
