import difflib
import json
from collections import defaultdict

from fastapi import HTTPException, status
from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session, aliased, joinedload

from app.models import (
    AIBatchJob,
    AIBatchJobItem,
    AIReviewDraft,
    ChangeItem,
    ChangeItemRequirementLink,
    CompareRun,
    DocumentBlock,
    DocumentSurface,
    DocumentTable,
    DocumentTableRow,
    DocumentVersion,
)
from app.models.mixins import utcnow
from app.schemas.compare import CompareDocumentRead, CompareVersionRead
from app.services import ai_batch_jobs as ai_batch_job_service
from app.services.text_normalization import nfc


_PARSED_STATUSES = {"parsed", "parsed_with_warnings"}
_COMPLETED_COMPARE_STATUSES = {"completed", "completed_with_warnings"}
_ROOT_SECTION = "__ROOT__"
_KEY_FAMILY_ALIASES = {
    "requirement_id": {"requirement id", "req id", "req_id", "requirement_id"},
    "test_case_id": {"test case id", "tc id", "test_case_id", "test case_id"},
    "parameter": {"parameter", "param"},
    "field": {"field"},
    "name": {"name"},
    "code": {"code"},
    "id": {"id"},
}
_KEY_FAMILY_PRIORITY = [
    "requirement_id",
    "test_case_id",
    "parameter",
    "field",
    "name",
    "code",
    "id",
]


def create_compare_run(
    session: Session,
    document_id: int,
    source_version_id: int,
    target_version_id: int,
    actor_user_id: int | None,
) -> dict[str, object]:
    source_version = _get_parsed_version(session, document_id, source_version_id)
    target_version = _get_parsed_version(session, document_id, target_version_id)

    if source_version.id == target_version.id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Source and target versions must be different",
        )

    compare_run = CompareRun(
        source_version_id=source_version.id,
        target_version_id=target_version.id,
        source_parse_run_id=source_version.active_parse_run_id,
        target_parse_run_id=target_version.active_parse_run_id,
        triggered_by_user_id=actor_user_id,
        compare_version="v1",
        compare_status="running",
        warning_count=0,
    )
    session.add(compare_run)
    session.commit()
    session.refresh(compare_run)

    try:
        change_items, warnings = _build_change_items(session, compare_run)
        session.add_all(change_items)

        summary = _build_summary(change_items)
        compare_run.compare_status = "completed_with_warnings" if warnings else "completed"
        compare_run.completed_at = utcnow()
        compare_run.error_message = None
        compare_run.warning_count = len(warnings)
        compare_run.summary_json = json.dumps(
            {
                **summary,
                "warnings": warnings,
            },
            separators=(",", ":"),
            ensure_ascii=True,
        )
        session.add(compare_run)
        session.commit()
        session.refresh(compare_run)
        return get_compare_run_detail(session, compare_run.id)
    except Exception as exc:
        session.rollback()
        failed_run = session.get(CompareRun, compare_run.id)
        if failed_run is not None:
            failed_run.compare_status = "failed"
            failed_run.completed_at = utcnow()
            failed_run.error_message = str(exc)
            failed_run.warning_count = 0
            failed_run.summary_json = json.dumps(_empty_summary(), separators=(",", ":"), ensure_ascii=True)
            session.add(failed_run)
            session.commit()
        raise


def get_compare_run_detail(session: Session, compare_run_id: int) -> dict[str, object]:
    compare_run = _get_compare_run_or_404(session, compare_run_id)
    return _serialize_compare_run_detail(
        compare_run,
        is_superseded=is_compare_run_superseded(session, compare_run),
        selected_change_item_id=_get_first_compare_run_change_item_id(session, compare_run.id),
        has_ai_review_drafts=_has_ai_review_drafts(session, compare_run.id),
        impact_summary_ready=_impact_summary_ready(session, compare_run.id),
        active_ai_batch_job=ai_batch_job_service.get_active_ai_batch_job_summary(session, compare_run.id),
        ai_batch_summary=ai_batch_job_service.get_latest_ai_batch_job_summary(session, compare_run.id),
    )


def list_document_compare_run_details(
    session: Session,
    document_id: int,
    *,
    latest_per_pair: bool = False,
    fresh_only: bool = False,
) -> list[dict[str, object]]:
    compare_runs = _list_document_compare_runs(
        session,
        document_id,
        latest_per_pair=latest_per_pair,
        fresh_only=fresh_only,
    )
    if not compare_runs:
        return []

    compare_run_ids = [compare_run.id for compare_run in compare_runs]
    max_completed_id_by_pair = _load_max_completed_id_by_pair(session, compare_runs)
    first_item_ids_by_run = _get_first_change_item_ids_by_compare_run(session, compare_run_ids)
    flags_by_run = _load_compare_run_detail_flags(session, compare_run_ids)
    active_jobs_by_run, latest_jobs_by_run = _load_compare_run_batch_job_summaries(
        session, compare_run_ids
    )

    details: list[dict[str, object]] = []
    for compare_run in compare_runs:
        is_superseded = (
            compare_run.compare_status in _COMPLETED_COMPARE_STATUSES
            and compare_run.id
            < max_completed_id_by_pair.get(
                (compare_run.source_version_id, compare_run.target_version_id),
                0,
            )
        )
        has_ai_review_drafts, impact_summary_ready = flags_by_run.get(
            compare_run.id, (False, False)
        )
        details.append(
            _serialize_compare_run_detail(
                compare_run,
                is_superseded=is_superseded,
                selected_change_item_id=first_item_ids_by_run.get(compare_run.id),
                has_ai_review_drafts=has_ai_review_drafts,
                impact_summary_ready=impact_summary_ready,
                active_ai_batch_job=active_jobs_by_run.get(compare_run.id),
                ai_batch_summary=latest_jobs_by_run.get(compare_run.id),
            )
        )
    return details


def _serialize_compare_run_detail(
    compare_run: CompareRun,
    *,
    is_superseded: bool,
    selected_change_item_id: int | None,
    has_ai_review_drafts: bool,
    impact_summary_ready: bool,
    active_ai_batch_job: dict[str, object] | None,
    ai_batch_summary: dict[str, object] | None,
) -> dict[str, object]:
    return {
        "id": compare_run.id,
        "compare_version": compare_run.compare_version,
        "compare_status": compare_run.compare_status,
        "started_at": compare_run.started_at,
        "completed_at": compare_run.completed_at,
        "source_parse_run_id": compare_run.source_parse_run_id,
        "target_parse_run_id": compare_run.target_parse_run_id,
        "is_stale": is_compare_run_stale(compare_run),
        "is_superseded": is_superseded,
        "warning_count": compare_run.warning_count,
        "warnings": _parse_warnings(compare_run.summary_json),
        "document": CompareDocumentRead.model_validate(compare_run.source_version.document).model_dump(mode="json"),
        "source_version": CompareVersionRead.model_validate(compare_run.source_version).model_dump(mode="json"),
        "target_version": CompareVersionRead.model_validate(compare_run.target_version).model_dump(mode="json"),
        "summary": _parse_summary(compare_run.summary_json),
        "selected_change_item_id": selected_change_item_id,
        "has_ai_review_drafts": has_ai_review_drafts,
        "impact_summary_ready": impact_summary_ready,
        "active_ai_batch_job": active_ai_batch_job,
        "ai_batch_summary": ai_batch_summary,
    }


def _compare_run_detail_options() -> tuple[object, ...]:
    return (
        joinedload(CompareRun.source_version).joinedload(DocumentVersion.document),
        joinedload(CompareRun.source_version).joinedload(DocumentVersion.uploaded_by),
        joinedload(CompareRun.source_version).joinedload(DocumentVersion.active_parse_run),
        joinedload(CompareRun.target_version).joinedload(DocumentVersion.uploaded_by),
        joinedload(CompareRun.target_version).joinedload(DocumentVersion.active_parse_run),
    )


def _list_document_compare_runs(
    session: Session,
    document_id: int,
    *,
    latest_per_pair: bool = False,
    fresh_only: bool = False,
) -> list[CompareRun]:
    SourceVersion = aliased(DocumentVersion)
    TargetVersion = aliased(DocumentVersion)

    if latest_per_pair:
        latest_id_query = (
            select(func.max(CompareRun.id).label("compare_run_id"))
            .join(SourceVersion, CompareRun.source_version_id == SourceVersion.id)
            .join(TargetVersion, CompareRun.target_version_id == TargetVersion.id)
            .where(
                SourceVersion.document_id == document_id,
                CompareRun.compare_status.in_(_COMPLETED_COMPARE_STATUSES),
            )
            .group_by(CompareRun.source_version_id, CompareRun.target_version_id)
        )
        if fresh_only:
            latest_id_query = latest_id_query.where(
                CompareRun.source_parse_run_id == SourceVersion.active_parse_run_id,
                CompareRun.target_parse_run_id == TargetVersion.active_parse_run_id,
            )

        latest_id_subquery = latest_id_query.subquery()
        statement = (
            select(CompareRun)
            .where(CompareRun.id.in_(select(latest_id_subquery.c.compare_run_id)))
            .options(*_compare_run_detail_options())
            .order_by(CompareRun.id)
        )
        return list(session.execute(statement).unique().scalars())

    statement = (
        select(CompareRun)
        .join(SourceVersion, CompareRun.source_version_id == SourceVersion.id)
        .where(SourceVersion.document_id == document_id)
        .options(*_compare_run_detail_options())
        .order_by(CompareRun.id)
    )
    if fresh_only:
        statement = statement.join(TargetVersion, CompareRun.target_version_id == TargetVersion.id).where(
            CompareRun.source_parse_run_id == SourceVersion.active_parse_run_id,
            CompareRun.target_parse_run_id == TargetVersion.active_parse_run_id,
        )
    return list(session.execute(statement).unique().scalars())


def _load_max_completed_id_by_pair(
    session: Session,
    compare_runs: list[CompareRun],
) -> dict[tuple[int, int], int]:
    source_version_ids = sorted(
        {
            compare_run.source_version_id
            for compare_run in compare_runs
            if compare_run.compare_status in _COMPLETED_COMPARE_STATUSES
        }
    )
    if not source_version_ids:
        return {}
    rows = session.execute(
        select(
            CompareRun.source_version_id,
            CompareRun.target_version_id,
            func.max(CompareRun.id),
        )
        .where(
            CompareRun.source_version_id.in_(source_version_ids),
            CompareRun.compare_status.in_(_COMPLETED_COMPARE_STATUSES),
        )
        .group_by(CompareRun.source_version_id, CompareRun.target_version_id)
    ).all()
    return {
        (int(source_version_id), int(target_version_id)): int(max_id)
        for source_version_id, target_version_id, max_id in rows
    }


def _load_compare_run_detail_flags(
    session: Session,
    compare_run_ids: list[int],
) -> dict[int, tuple[bool, bool]]:
    rows = session.execute(
        select(
            CompareRun.id,
            select(AIReviewDraft.id)
            .join(ChangeItem, ChangeItem.id == AIReviewDraft.change_item_id)
            .where(ChangeItem.compare_run_id == CompareRun.id)
            .exists()
            .label("has_ai_review_drafts"),
            select(ChangeItemRequirementLink.id)
            .join(ChangeItem, ChangeItem.id == ChangeItemRequirementLink.change_item_id)
            .where(ChangeItem.compare_run_id == CompareRun.id)
            .exists()
            .label("impact_summary_ready"),
        ).where(CompareRun.id.in_(compare_run_ids))
    ).all()
    return {
        int(run_id): (bool(has_drafts), bool(has_links))
        for run_id, has_drafts, has_links in rows
    }


def _load_compare_run_batch_job_summaries(
    session: Session,
    compare_run_ids: list[int],
) -> tuple[dict[int, dict[str, object]], dict[int, dict[str, object]]]:
    latest_id_subq = (
        select(func.max(AIBatchJob.id).label("job_id"))
        .where(AIBatchJob.compare_run_id.in_(compare_run_ids))
        .group_by(AIBatchJob.compare_run_id)
    )
    active_id_subq = (
        select(func.max(AIBatchJob.id).label("job_id"))
        .where(
            AIBatchJob.compare_run_id.in_(compare_run_ids),
            AIBatchJob.status.in_(ai_batch_job_service.ACTIVE_JOB_STATUSES),
        )
        .group_by(AIBatchJob.compare_run_id)
    )
    jobs = list(
        session.scalars(
            select(AIBatchJob).where(
                or_(AIBatchJob.id.in_(latest_id_subq), AIBatchJob.id.in_(active_id_subq))
            )
        )
    )

    latest_jobs_by_run: dict[int, AIBatchJob] = {}
    active_jobs_by_run: dict[int, AIBatchJob] = {}
    for job in jobs:
        prev_latest = latest_jobs_by_run.get(job.compare_run_id)
        if prev_latest is None or job.id > prev_latest.id:
            latest_jobs_by_run[job.compare_run_id] = job
        if job.status in ai_batch_job_service.ACTIVE_JOB_STATUSES:
            prev_active = active_jobs_by_run.get(job.compare_run_id)
            if prev_active is None or job.id > prev_active.id:
                active_jobs_by_run[job.compare_run_id] = job

    active_summaries = {
        run_id: ai_batch_job_service.serialize_job(job, active=True)
        for run_id, job in active_jobs_by_run.items()
    }
    latest_summaries = {
        run_id: ai_batch_job_service.serialize_job(
            job, active=job.status in ai_batch_job_service.ACTIVE_JOB_STATUSES
        )
        for run_id, job in latest_jobs_by_run.items()
    }
    return active_summaries, latest_summaries


def is_compare_run_stale(compare_run: CompareRun) -> bool:
    return not (
        _is_compare_version_current(compare_run.source_version, compare_run.source_parse_run_id)
        and _is_compare_version_current(compare_run.target_version, compare_run.target_parse_run_id)
    )


def _is_compare_version_current(version: DocumentVersion | None, parse_run_id: int | None) -> bool:
    return (
        version is not None
        and version.parse_status in _PARSED_STATUSES
        and version.active_parse_run_id is not None
        and version.active_parse_run_id == parse_run_id
    )


def is_compare_run_superseded(session: Session, compare_run: CompareRun) -> bool:
    if compare_run.compare_status not in _COMPLETED_COMPARE_STATUSES:
        return False

    newer_compare_run_id = session.scalar(
        select(CompareRun.id)
        .where(
            CompareRun.source_version_id == compare_run.source_version_id,
            CompareRun.target_version_id == compare_run.target_version_id,
            CompareRun.compare_status.in_(_COMPLETED_COMPARE_STATUSES),
            CompareRun.id > compare_run.id,
        )
        .order_by(CompareRun.id.desc())
        .limit(1)
    )
    return newer_compare_run_id is not None


def ensure_compare_run_is_current(session: Session, compare_run: CompareRun) -> None:
    if is_compare_run_stale(compare_run):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                "Compare run is stale because one of its drafts was parsed again. "
                "Run Compare again before updating review, AI, or traceability data."
            ),
        )
    if is_compare_run_superseded(session, compare_run):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                "Compare run is superseded by a newer run for the same draft pair. "
                "Use the latest compare run before updating review, AI, or traceability data."
            ),
        )


def list_compare_run_change_items(session: Session, compare_run_id: int) -> list[dict[str, object]]:
    compare_run = _get_compare_run_or_404(session, compare_run_id)
    active_job_item_statuses = _load_active_job_item_statuses(session, compare_run.id)
    change_items = list(
        session.scalars(
            select(ChangeItem)
            .where(ChangeItem.compare_run_id == compare_run.id)
            .options(
                joinedload(ChangeItem.ai_review_draft),
                joinedload(ChangeItem.source_block).joinedload(DocumentBlock.surface),
                joinedload(ChangeItem.target_block).joinedload(DocumentBlock.surface),
            )
        )
    )

    serialized_items = [
        _serialize_queue_item(change_item, active_job_item_statuses.get(change_item.id))
        for change_item in change_items
    ]
    return sorted(serialized_items, key=lambda item: item["sort_key"])


def list_compare_run_change_items_page(
    session: Session,
    compare_run_id: int,
    *,
    limit: int,
    offset: int,
    search: str | None = None,
    change_type: str | None = None,
    review_status: str | None = None,
    ai_status: str | None = None,
) -> dict[str, object]:
    compare_run = _get_compare_run_or_404(session, compare_run_id)
    active_job = _get_active_ai_batch_job(session, compare_run.id)
    filters = _build_change_item_filters(
        compare_run.id,
        search=search,
        change_type=change_type,
        review_status=review_status,
        ai_status=ai_status,
        active_job_id=active_job.id if active_job is not None else None,
    )
    total_count = int(session.scalar(select(func.count(ChangeItem.id)).where(*filters)) or 0)
    active_job_item_statuses = _load_active_job_item_statuses(session, compare_run.id)

    page_statement, sort_expressions = _change_item_page_query()
    change_items = list(
        session.execute(
            page_statement
            .where(*filters)
            .order_by(*sort_expressions)
            .offset(offset)
            .limit(limit)
        )
        .unique()
        .scalars()
    )

    return {
        "items": [
            _serialize_queue_item(
                change_item,
                active_job_item_statuses.get(change_item.id),
            )
            for change_item in change_items
        ],
        "total_count": total_count,
        "limit": limit,
        "offset": offset,
        "review_counts": _count_review_statuses(session, filters),
    }


def _serialize_queue_item(
    change_item: ChangeItem,
    active_job_item_status: str | None,
) -> dict[str, object]:
    ai_generation_status = _resolve_ai_generation_status(change_item, active_job_item_status)
    return {
        "id": change_item.id,
        "compare_run_id": change_item.compare_run_id,
        "change_type": change_item.change_type,
        "review_status": change_item.review_status,
        "section_title": change_item.section_title,
        "surface_type": change_item.surface_type,
        "surface_key": change_item.surface_key,
        "container_type": change_item.container_type,
        "container_key": change_item.container_key,
        "table_key": change_item.table_key,
        "row_key": change_item.row_key,
        "old_content": change_item.old_content,
        "new_content": change_item.new_content,
        "summary": change_item.summary,
        "ai_generation_status": ai_generation_status,
        "has_ai_review_draft": change_item.ai_review_draft is not None or ai_generation_status != "not_requested",
        "sort_key": _build_sort_key(change_item),
    }


def _get_active_ai_batch_job(session: Session, compare_run_id: int) -> AIBatchJob | None:
    return session.scalar(
        select(AIBatchJob)
        .where(
            AIBatchJob.compare_run_id == compare_run_id,
            AIBatchJob.status.in_(("queued", "running")),
        )
        .order_by(AIBatchJob.id.desc())
    )


def _build_change_item_filters(
    compare_run_id: int,
    *,
    search: str | None,
    change_type: str | None,
    review_status: str | None,
    ai_status: str | None,
    active_job_id: int | None,
) -> list[object]:
    filters: list[object] = [ChangeItem.compare_run_id == compare_run_id]

    if change_type and change_type != "all":
        filters.append(ChangeItem.change_type == change_type)
    if review_status and review_status != "all":
        filters.append(ChangeItem.review_status == review_status)

    normalized_search = _normalize_optional_text(search)
    if normalized_search:
        escaped_search = _escape_like_pattern(normalized_search)
        search_pattern = f"%{escaped_search}%"
        filters.append(
            or_(
                func.lower(func.coalesce(ChangeItem.section_title, "")).like(search_pattern, escape="\\"),
                func.lower(func.coalesce(ChangeItem.surface_key, "")).like(search_pattern, escape="\\"),
                func.lower(func.coalesce(ChangeItem.summary, "")).like(search_pattern, escape="\\"),
                func.lower(func.coalesce(ChangeItem.old_content, "")).like(search_pattern, escape="\\"),
                func.lower(func.coalesce(ChangeItem.new_content, "")).like(search_pattern, escape="\\"),
            )
        )

    normalized_ai_status = _normalize_optional_text(ai_status) or "all"
    if normalized_ai_status == "all":
        return filters

    any_draft_exists = (
        select(AIReviewDraft.id)
        .where(AIReviewDraft.change_item_id == ChangeItem.id)
        .exists()
    )
    draft_status_exists = (
        select(AIReviewDraft.id)
        .where(
            AIReviewDraft.change_item_id == ChangeItem.id,
            AIReviewDraft.generation_status == normalized_ai_status,
        )
        .exists()
    )
    active_job_item_exists = None
    if active_job_id is not None:
        active_job_item_exists = (
            select(AIBatchJobItem.id)
            .where(
                AIBatchJobItem.job_id == active_job_id,
                AIBatchJobItem.change_item_id == ChangeItem.id,
                AIBatchJobItem.status.in_(("queued", "running")),
            )
            .exists()
        )

    if normalized_ai_status in {"generated", "failed"}:
        filters.append(draft_status_exists)
    elif normalized_ai_status == "pending":
        if active_job_item_exists is None:
            filters.append(draft_status_exists)
        else:
            filters.append(or_(draft_status_exists, active_job_item_exists))
    elif normalized_ai_status == "not_requested":
        filters.append(~any_draft_exists)
        if active_job_item_exists is not None:
            filters.append(~active_job_item_exists)

    return filters


def _anchor_sort_expressions(
    TargetBlock,
    SourceBlock,
    TargetSurface,
    SourceSurface,
) -> tuple[object, ...]:
    anchor_surface_order = func.coalesce(
        TargetSurface.logical_order_index,
        SourceSurface.logical_order_index,
        9999,
    )
    anchor_block_order = func.coalesce(
        TargetBlock.surface_order_index,
        SourceBlock.surface_order_index,
        999999,
    )
    target_missing_rank = case((ChangeItem.target_block_id.isnot(None), 0), else_=1)
    return (
        anchor_surface_order,
        anchor_block_order,
        target_missing_rank,
        ChangeItem.id,
    )


def _change_item_page_query() -> tuple[object, tuple[object, ...]]:
    TargetBlock = aliased(DocumentBlock)
    SourceBlock = aliased(DocumentBlock)
    TargetSurface = aliased(DocumentSurface)
    SourceSurface = aliased(DocumentSurface)

    statement = (
        select(ChangeItem)
        .outerjoin(TargetBlock, ChangeItem.target_block_id == TargetBlock.id)
        .outerjoin(SourceBlock, ChangeItem.source_block_id == SourceBlock.id)
        .outerjoin(TargetSurface, TargetBlock.surface_id == TargetSurface.id)
        .outerjoin(SourceSurface, SourceBlock.surface_id == SourceSurface.id)
        .options(
            joinedload(ChangeItem.ai_review_draft),
            joinedload(ChangeItem.source_block).joinedload(DocumentBlock.surface),
            joinedload(ChangeItem.target_block).joinedload(DocumentBlock.surface),
        )
    )
    return statement, _anchor_sort_expressions(
        TargetBlock,
        SourceBlock,
        TargetSurface,
        SourceSurface,
    )


def _get_first_change_item_ids_by_compare_run(
    session: Session,
    compare_run_ids: list[int],
) -> dict[int, int]:
    TargetBlock = aliased(DocumentBlock)
    SourceBlock = aliased(DocumentBlock)
    TargetSurface = aliased(DocumentSurface)
    SourceSurface = aliased(DocumentSurface)

    sort_expressions = _anchor_sort_expressions(
        TargetBlock,
        SourceBlock,
        TargetSurface,
        SourceSurface,
    )
    ranked_subquery = (
        select(
            ChangeItem.compare_run_id.label("compare_run_id"),
            ChangeItem.id.label("change_item_id"),
            func.row_number()
            .over(
                partition_by=ChangeItem.compare_run_id,
                order_by=sort_expressions,
            )
            .label("rn"),
        )
        .outerjoin(TargetBlock, ChangeItem.target_block_id == TargetBlock.id)
        .outerjoin(SourceBlock, ChangeItem.source_block_id == SourceBlock.id)
        .outerjoin(TargetSurface, TargetBlock.surface_id == TargetSurface.id)
        .outerjoin(SourceSurface, SourceBlock.surface_id == SourceSurface.id)
        .where(ChangeItem.compare_run_id.in_(compare_run_ids))
        .subquery()
    )
    rows = session.execute(
        select(
            ranked_subquery.c.compare_run_id,
            ranked_subquery.c.change_item_id,
        ).where(ranked_subquery.c.rn == 1)
    ).all()
    return {int(run_id): int(item_id) for run_id, item_id in rows}


def _count_review_statuses(session: Session, filters: list[object]) -> dict[str, int]:
    counts = {
        "total": 0,
        "open": 0,
        "in_review": 0,
        "resolved": 0,
    }
    rows = session.execute(
        select(ChangeItem.review_status, func.count(ChangeItem.id))
        .where(*filters)
        .group_by(ChangeItem.review_status)
    )
    for review_status, count in rows:
        item_count = int(count or 0)
        counts["total"] += item_count
        normalized_status = str(review_status or "open").lower()
        if normalized_status == "resolved":
            counts["resolved"] += item_count
        elif normalized_status == "in_review":
            counts["in_review"] += item_count
        else:
            counts["open"] += item_count
    return counts


def _get_first_compare_run_change_item_id(session: Session, compare_run_id: int) -> int | None:
    page_statement, sort_expressions = _change_item_page_query()
    change_item = (
        session.execute(
            page_statement
            .where(ChangeItem.compare_run_id == compare_run_id)
            .order_by(*sort_expressions)
            .limit(1)
        )
        .unique()
        .scalars()
        .first()
    )
    return change_item.id if change_item is not None else None


def _get_parsed_version(session: Session, document_id: int, version_id: int) -> DocumentVersion:
    version = session.get(DocumentVersion, version_id)
    if version is None or version.document_id != document_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document version not found")
    if version.parse_status not in _PARSED_STATUSES or version.active_parse_run_id is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Both document versions must be parsed before compare",
        )
    return version


def _get_compare_run_or_404(session: Session, compare_run_id: int) -> CompareRun:
    compare_run = session.scalar(
        select(CompareRun)
        .where(CompareRun.id == compare_run_id)
        .options(*_compare_run_detail_options())
    )
    if compare_run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Compare run not found")
    return compare_run


def _build_change_items(
    session: Session,
    compare_run: CompareRun,
) -> tuple[list[ChangeItem], list[str]]:
    source_blocks = _load_blocks_for_parse_run(session, compare_run.source_parse_run_id)
    target_blocks = _load_blocks_for_parse_run(session, compare_run.target_parse_run_id)
    source_tables = _load_tables_for_parse_run(session, compare_run.source_parse_run_id)
    target_tables = _load_tables_for_parse_run(session, compare_run.target_parse_run_id)

    change_items: list[ChangeItem] = []
    warnings: list[str] = []

    change_items.extend(_compare_text_blocks(compare_run, source_blocks, target_blocks))

    table_change_items, table_warnings = _compare_tables(compare_run, source_tables, target_tables)
    change_items.extend(table_change_items)
    warnings.extend(table_warnings)

    return change_items, sorted(set(warnings))


def _load_blocks_for_parse_run(session: Session, parse_run_id: int) -> list[DocumentBlock]:
    statement = (
        select(DocumentBlock)
        .where(DocumentBlock.parse_run_id == parse_run_id)
        .options(
            joinedload(DocumentBlock.surface),
            joinedload(DocumentBlock.table_row).joinedload(DocumentTableRow.table),
        )
    )
    blocks = session.execute(statement).unique().scalars().all()
    return sorted(blocks, key=lambda block: (block.surface.logical_order_index, block.surface_order_index))


def _load_tables_for_parse_run(session: Session, parse_run_id: int) -> list[DocumentTable]:
    statement = (
        select(DocumentTable)
        .where(DocumentTable.parse_run_id == parse_run_id)
        .options(
            joinedload(DocumentTable.surface),
            joinedload(DocumentTable.columns),
            joinedload(DocumentTable.rows).joinedload(DocumentTableRow.document_block),
        )
    )
    tables = session.execute(statement).unique().scalars().all()
    return sorted(tables, key=lambda table: (table.surface.logical_order_index, table.table_order_index))


def _compare_text_blocks(
    compare_run: CompareRun,
    source_blocks: list[DocumentBlock],
    target_blocks: list[DocumentBlock],
) -> list[ChangeItem]:
    source_partitions = _partition_text_blocks(source_blocks)
    target_partitions = _partition_text_blocks(target_blocks)
    partition_keys = _sorted_partition_keys(set(source_partitions) | set(target_partitions))

    change_items: list[ChangeItem] = []
    for partition_key in partition_keys:
        change_items.extend(
            _compare_text_partition(
                compare_run,
                source_partitions.get(partition_key, []),
                target_partitions.get(partition_key, []),
            )
        )
    return change_items


def _partition_text_blocks(
    blocks: list[DocumentBlock],
) -> dict[tuple[str, str], list[DocumentBlock]]:
    partitions: dict[tuple[str, str], list[DocumentBlock]] = defaultdict(list)
    for block in blocks:
        if block.block_type == "table_row":
            continue
        partition_key = (
            ("page", "pdf-pages")
            if block.surface.surface_type == "page"
            else (block.surface.surface_type, block.surface.surface_key)
        )
        partitions[partition_key].append(block)
    return partitions


def _compare_text_partition(
    compare_run: CompareRun,
    source_blocks: list[DocumentBlock],
    target_blocks: list[DocumentBlock],
) -> list[ChangeItem]:
    matches_with_sentinel = _build_lcs_pairs(source_blocks, target_blocks) + [
        (len(source_blocks), len(target_blocks))
    ]
    previous_source_index = -1
    previous_target_index = -1
    change_items: list[ChangeItem] = []

    for source_index, target_index in matches_with_sentinel:
        source_window = source_blocks[previous_source_index + 1 : source_index]
        target_window = target_blocks[previous_target_index + 1 : target_index]
        change_items.extend(_compare_text_window(compare_run, source_window, target_window))
        previous_source_index = source_index
        previous_target_index = target_index

    return change_items


def _compare_text_window(
    compare_run: CompareRun,
    source_window: list[DocumentBlock],
    target_window: list[DocumentBlock],
) -> list[ChangeItem]:
    if not source_window and not target_window:
        return []

    if (
        source_window
        and target_window
        and len(source_window) == len(target_window)
        and all(
            _can_pair_text_replacement(source_block, target_block)
            for source_block, target_block in zip(source_window, target_window, strict=True)
        )
    ):
        change_items: list[ChangeItem] = []
        for source_block, target_block in zip(source_window, target_window, strict=True):
            if nfc(source_block.normalized_content) == nfc(target_block.normalized_content):
                continue
            change_items.append(_build_change_item(compare_run, "modified", source_block, target_block))
        return change_items

    return [
        *[_build_change_item(compare_run, "removed", source_block, None) for source_block in source_window],
        *[_build_change_item(compare_run, "added", None, target_block) for target_block in target_window],
    ]


def _build_lcs_pairs(
    source_blocks: list[DocumentBlock],
    target_blocks: list[DocumentBlock],
) -> list[tuple[int, int]]:
    source_signatures = [_build_text_signature(block) for block in source_blocks]
    target_signatures = [_build_text_signature(block) for block in target_blocks]
    source_len = len(source_signatures)
    target_len = len(target_signatures)

    prefix_len = 0
    min_len = min(source_len, target_len)
    while prefix_len < min_len and source_signatures[prefix_len] == target_signatures[prefix_len]:
        prefix_len += 1

    source_end = source_len
    target_end = target_len
    while (
        source_end > prefix_len
        and target_end > prefix_len
        and source_signatures[source_end - 1] == target_signatures[target_end - 1]
    ):
        source_end -= 1
        target_end -= 1

    pairs: list[tuple[int, int]] = [(idx, idx) for idx in range(prefix_len)]

    source_mid = source_signatures[prefix_len:source_end]
    target_mid = target_signatures[prefix_len:target_end]
    if source_mid and target_mid:
        matcher = difflib.SequenceMatcher(None, source_mid, target_mid, autojunk=False)
        for match in matcher.get_matching_blocks():
            for offset in range(match.size):
                pairs.append((prefix_len + match.a + offset, prefix_len + match.b + offset))

    for offset in range(source_len - source_end):
        pairs.append((source_end + offset, target_end + offset))

    return pairs


def _build_text_signature(block: DocumentBlock) -> tuple[str, str, str]:
    return (
        block.block_type,
        _section_signature(block.section_title),
        nfc(block.normalized_content),
    )


def _section_signature(section_title: str | None) -> str:
    normalized = " ".join(nfc(section_title).split())
    return normalized or _ROOT_SECTION


def _can_pair_text_replacement(source_block: DocumentBlock, target_block: DocumentBlock) -> bool:
    if source_block.block_type != target_block.block_type:
        return False

    source_section = _normalize_optional_text(source_block.section_title)
    target_section = _normalize_optional_text(target_block.section_title)
    return source_section == target_section or not source_section or not target_section


def _compare_tables(
    compare_run: CompareRun,
    source_tables: list[DocumentTable],
    target_tables: list[DocumentTable],
) -> tuple[list[ChangeItem], list[str]]:
    source_partitions = _partition_tables_by_surface(source_tables)
    target_partitions = _partition_tables_by_surface(target_tables)
    partition_keys = _sorted_partition_keys(set(source_partitions) | set(target_partitions))

    change_items: list[ChangeItem] = []
    warnings: list[str] = []

    for partition_key in partition_keys:
        paired_tables, unpaired_source, unpaired_target, partition_warnings = _align_tables(
            source_partitions.get(partition_key, []),
            target_partitions.get(partition_key, []),
        )
        warnings.extend(partition_warnings)

        for source_table, target_table in paired_tables:
            table_change_items, table_warnings = _compare_table_pair(compare_run, source_table, target_table)
            change_items.extend(table_change_items)
            warnings.extend(table_warnings)

        for source_table in unpaired_source:
            for row in _sorted_rows(source_table.rows):
                change_items.append(_build_change_item(compare_run, "removed", row.document_block, None))
        for target_table in unpaired_target:
            for row in _sorted_rows(target_table.rows):
                change_items.append(_build_change_item(compare_run, "added", None, row.document_block))

    return change_items, warnings


def _partition_tables_by_surface(
    tables: list[DocumentTable],
) -> dict[tuple[str, str], list[DocumentTable]]:
    partitions: dict[tuple[str, str], list[DocumentTable]] = defaultdict(list)
    for table in tables:
        partitions[(table.surface.surface_type, table.surface.surface_key)].append(table)
    return partitions


def _align_tables(
    source_tables: list[DocumentTable],
    target_tables: list[DocumentTable],
) -> tuple[list[tuple[DocumentTable, DocumentTable]], list[DocumentTable], list[DocumentTable], list[str]]:
    paired_tables: list[tuple[DocumentTable, DocumentTable]] = []
    warnings: list[str] = []
    matched_source_ids: set[int] = set()
    matched_target_ids: set[int] = set()

    for key_builder in (_caption_identity, _header_identity):
        source_buckets = _build_table_identity_buckets(source_tables, matched_source_ids, key_builder)
        target_buckets = _build_table_identity_buckets(target_tables, matched_target_ids, key_builder)
        for identity in sorted(set(source_buckets) & set(target_buckets)):
            source_bucket = source_buckets[identity]
            target_bucket = target_buckets[identity]
            if len(source_bucket) == 1 and len(target_bucket) == 1:
                source_table = source_bucket[0]
                target_table = target_bucket[0]
                paired_tables.append((source_table, target_table))
                matched_source_ids.add(source_table.id)
                matched_target_ids.add(target_table.id)

    remaining_source = sorted(
        [table for table in source_tables if table.id not in matched_source_ids],
        key=lambda table: table.table_order_index,
    )
    remaining_target = sorted(
        [table for table in target_tables if table.id not in matched_target_ids],
        key=lambda table: table.table_order_index,
    )

    if remaining_source and remaining_target:
        warnings.append("Compare used table order fallback for one or more tables.")
        paired_count = min(len(remaining_source), len(remaining_target))
        paired_tables.extend(
            list(zip(remaining_source[:paired_count], remaining_target[:paired_count], strict=True))
        )
        remaining_source = remaining_source[paired_count:]
        remaining_target = remaining_target[paired_count:]

    return paired_tables, remaining_source, remaining_target, warnings


def _build_table_identity_buckets(
    tables: list[DocumentTable],
    matched_ids: set[int],
    key_builder,
) -> dict[tuple[str, str], list[DocumentTable]]:
    buckets: dict[tuple[str, str], list[DocumentTable]] = defaultdict(list)
    for table in tables:
        if table.id in matched_ids:
            continue
        identity = key_builder(table)
        if identity is not None:
            buckets[identity].append(table)
    return buckets


def _caption_identity(table: DocumentTable) -> tuple[str, str] | None:
    caption = _normalize_optional_text(table.normalized_caption_text)
    if not caption:
        return None
    return (caption, _section_signature(table.section_title))


def _header_identity(table: DocumentTable) -> tuple[str, str] | None:
    columns = sorted(table.columns, key=lambda column: column.column_index)
    if not columns:
        return None
    header_signature = tuple(_normalize_optional_text(column.normalized_header_text) for column in columns)
    return (json.dumps(header_signature), _section_signature(table.section_title))


def _compare_table_pair(
    compare_run: CompareRun,
    source_table: DocumentTable,
    target_table: DocumentTable,
) -> tuple[list[ChangeItem], list[str]]:
    change_items: list[ChangeItem] = []
    warnings: list[str] = []

    source_header_rows = [row for row in _sorted_rows(source_table.rows) if row.is_header_row]
    target_header_rows = [row for row in _sorted_rows(target_table.rows) if row.is_header_row]
    change_items.extend(_compare_header_rows(compare_run, source_header_rows, target_header_rows))

    source_data_rows = [row for row in _sorted_rows(source_table.rows) if not row.is_header_row]
    target_data_rows = [row for row in _sorted_rows(target_table.rows) if not row.is_header_row]

    candidate_key = _select_candidate_key(source_table, target_table, source_data_rows, target_data_rows)
    if candidate_key is not None:
        paired_rows, unpaired_source, unpaired_target = _align_rows_by_candidate_key(
            source_data_rows,
            target_data_rows,
            candidate_key,
        )
    else:
        warnings.append(
            f"Table row alignment fell back for {target_table.surface.surface_type}/{target_table.surface.surface_key} {target_table.table_key}."
        )
        if len(source_data_rows) == len(target_data_rows):
            paired_rows = list(zip(source_data_rows, target_data_rows, strict=True))
            unpaired_source = []
            unpaired_target = []
        else:
            paired_rows = []
            unpaired_source = source_data_rows
            unpaired_target = target_data_rows

    for source_row, target_row in paired_rows:
        source_block = source_row.document_block
        target_block = target_row.document_block
        if _table_row_compare_signature(source_block.normalized_content) == _table_row_compare_signature(
            target_block.normalized_content
        ):
            continue
        change_items.append(
            _build_change_item(
                compare_run,
                "modified",
                source_block,
                target_block,
                structured_diff_json=_build_structured_diff_json(source_row, target_row),
            )
        )

    for source_row in unpaired_source:
        change_items.append(_build_change_item(compare_run, "removed", source_row.document_block, None))
    for target_row in unpaired_target:
        change_items.append(_build_change_item(compare_run, "added", None, target_row.document_block))

    return change_items, warnings


def _compare_header_rows(
    compare_run: CompareRun,
    source_rows: list[DocumentTableRow],
    target_rows: list[DocumentTableRow],
) -> list[ChangeItem]:
    change_items: list[ChangeItem] = []
    paired_count = min(len(source_rows), len(target_rows))

    for index in range(paired_count):
        source_block = source_rows[index].document_block
        target_block = target_rows[index].document_block
        if _table_row_compare_signature(source_block.normalized_content) == _table_row_compare_signature(
            target_block.normalized_content
        ):
            continue
        change_items.append(
            _build_change_item(
                compare_run,
                "modified",
                source_block,
                target_block,
                structured_diff_json=_build_structured_diff_json(source_rows[index], target_rows[index]),
            )
        )

    for row in source_rows[paired_count:]:
        change_items.append(_build_change_item(compare_run, "removed", row.document_block, None))
    for row in target_rows[paired_count:]:
        change_items.append(_build_change_item(compare_run, "added", None, row.document_block))

    return change_items


def _select_candidate_key(
    source_table: DocumentTable,
    target_table: DocumentTable,
    source_rows: list[DocumentTableRow],
    target_rows: list[DocumentTableRow],
) -> tuple[str, str] | None:
    source_columns = sorted(source_table.columns, key=lambda column: column.column_index)
    target_columns = sorted(target_table.columns, key=lambda column: column.column_index)

    for family in _KEY_FAMILY_PRIORITY:
        source_candidates = [column for column in source_columns if _canonical_header_family(column.normalized_header_text) == family]
        target_candidates = [column for column in target_columns if _canonical_header_family(column.normalized_header_text) == family]
        for source_column in source_candidates:
            for target_column in target_candidates:
                if _column_pair_is_valid(source_rows, target_rows, source_column.column_key, target_column.column_key):
                    return (source_column.column_key, target_column.column_key)

    for source_column in source_columns:
        for target_column in target_columns:
            if source_column.column_index == target_column.column_index or _normalize_optional_text(
                source_column.normalized_header_text
            ) == _normalize_optional_text(target_column.normalized_header_text):
                if _column_pair_is_valid(source_rows, target_rows, source_column.column_key, target_column.column_key):
                    return (source_column.column_key, target_column.column_key)

    return None


def _column_pair_is_valid(
    source_rows: list[DocumentTableRow],
    target_rows: list[DocumentTableRow],
    source_column_key: str,
    target_column_key: str,
) -> bool:
    source_values = _non_empty_row_values(source_rows, source_column_key)
    target_values = _non_empty_row_values(target_rows, target_column_key)
    if not source_rows or not target_rows or not source_values or not target_values:
        return False

    source_coverage = len(source_values) / len(source_rows)
    target_coverage = len(target_values) / len(target_rows)
    return (
        source_coverage >= 0.8
        and target_coverage >= 0.8
        and len(source_values) == len(set(source_values))
        and len(target_values) == len(set(target_values))
    )


def _align_rows_by_candidate_key(
    source_rows: list[DocumentTableRow],
    target_rows: list[DocumentTableRow],
    candidate_key: tuple[str, str],
) -> tuple[list[tuple[DocumentTableRow, DocumentTableRow]], list[DocumentTableRow], list[DocumentTableRow]]:
    source_column_key, target_column_key = candidate_key
    source_lookup = {
        _row_value(row, source_column_key): row
        for row in source_rows
        if _row_value(row, source_column_key)
    }
    matched_values: set[str] = set()
    paired_rows: list[tuple[DocumentTableRow, DocumentTableRow]] = []

    for target_row in sorted(target_rows, key=lambda row: row.row_index):
        value = _row_value(target_row, target_column_key)
        if value and value in source_lookup:
            paired_rows.append((source_lookup[value], target_row))
            matched_values.add(value)

    unpaired_source = [
        row for row in source_rows if not (_row_value(row, source_column_key) and _row_value(row, source_column_key) in matched_values)
    ]
    unpaired_target = [
        row for row in target_rows if not (_row_value(row, target_column_key) and _row_value(row, target_column_key) in matched_values)
    ]
    return paired_rows, unpaired_source, unpaired_target


def _build_change_item(
    compare_run: CompareRun,
    change_type: str,
    source_block: DocumentBlock | None,
    target_block: DocumentBlock | None,
    *,
    structured_diff_json: str | None = None,
) -> ChangeItem:
    context_block = target_block or source_block
    assert context_block is not None
    table_key = context_block.table_row.table.table_key if context_block.table_row is not None else None
    row_key = context_block.table_row.row_key if context_block.table_row is not None else None
    container_type = "table" if context_block.block_type == "table_row" else "text_flow"
    container_key = table_key or context_block.surface.surface_key

    old_content = source_block.raw_content if source_block is not None else None
    new_content = target_block.raw_content if target_block is not None else None

    if change_type == "modified":
        summary = f"Modified {context_block.block_type} in {context_block.surface.surface_type}"
    elif change_type == "removed":
        summary = f"Removed {context_block.block_type} from {context_block.surface.surface_type}"
    else:
        summary = f"Added {context_block.block_type} in {context_block.surface.surface_type}"

    return ChangeItem(
        compare_run_id=compare_run.id,
        source_version_id=compare_run.source_version_id,
        target_version_id=compare_run.target_version_id,
        source_block_id=source_block.id if source_block is not None else None,
        target_block_id=target_block.id if target_block is not None else None,
        change_type=change_type,
        section_title=context_block.section_title,
        surface_type=context_block.surface.surface_type,
        surface_key=context_block.surface.surface_key,
        container_type=container_type,
        container_key=container_key,
        table_key=table_key,
        row_key=row_key,
        old_content=old_content,
        new_content=new_content,
        summary=summary,
        change_context_json=json.dumps(
            {
                "source_block_id": source_block.id if source_block is not None else None,
                "target_block_id": target_block.id if target_block is not None else None,
                "block_type": context_block.block_type,
                "surface_type": context_block.surface.surface_type,
                "surface_key": context_block.surface.surface_key,
            },
            separators=(",", ":"),
            ensure_ascii=True,
        ),
        structured_diff_json=structured_diff_json,
    )


def _build_structured_diff_json(source_row: DocumentTableRow, target_row: DocumentTableRow) -> str | None:
    source_cells = _row_cells(source_row)
    target_cells = _row_cells(target_row)
    source_by_key = {cell["column_key"]: cell for cell in source_cells}
    source_by_index = {cell["column_index"]: cell for cell in source_cells}

    changed_columns: list[dict[str, object]] = []
    used_source_keys: set[str] = set()

    for target_cell in target_cells:
        source_cell = source_by_key.get(target_cell["column_key"])
        if source_cell is None:
            source_cell = source_by_index.get(target_cell["column_index"])
        if source_cell is None:
            source_cell = _find_source_cell_by_header_family(source_cells, target_cell)

        if source_cell is not None:
            used_source_keys.add(source_cell["column_key"])

        old_value = source_cell["raw_value"] if source_cell is not None else None
        new_value = target_cell["raw_value"]
        old_normalized = _cell_compare_value(source_cell) if source_cell is not None else None
        new_normalized = _cell_compare_value(target_cell)

        if old_normalized != new_normalized:
            changed_columns.append(
                {
                    "column_key": target_cell["column_key"],
                    "header_text": target_cell["header_text"],
                    "old_value": old_value,
                    "new_value": new_value,
                }
            )

    for source_cell in source_cells:
        if source_cell["column_key"] in used_source_keys:
            continue
        changed_columns.append(
            {
                "column_key": source_cell["column_key"],
                "header_text": source_cell["header_text"],
                "old_value": source_cell["raw_value"],
                "new_value": None,
            }
        )

    if not changed_columns:
        return None

    return json.dumps(
        {"changed_columns": changed_columns},
        separators=(",", ":"),
        ensure_ascii=True,
    )


def _find_source_cell_by_header_family(
    source_cells: list[dict[str, object]],
    target_cell: dict[str, object],
) -> dict[str, object] | None:
    target_family = _canonical_header_family(target_cell["normalized_header_text"])
    if target_family is None:
        return None
    candidates = [
        cell
        for cell in source_cells
        if _canonical_header_family(cell["normalized_header_text"]) == target_family
    ]
    return candidates[0] if len(candidates) == 1 else None


def _build_summary(change_items: list[ChangeItem]) -> dict[str, int]:
    summary = _empty_summary()
    for change_item in change_items:
        summary["total_changes"] += 1
        summary[change_item.change_type] += 1
    return summary


def _empty_summary() -> dict[str, int]:
    return {
        "total_changes": 0,
        "added": 0,
        "removed": 0,
        "modified": 0,
    }


def _parse_summary(summary_json: str | None) -> dict[str, int]:
    if not summary_json:
        return _empty_summary()
    payload = json.loads(summary_json)
    return {
        "total_changes": int(payload.get("total_changes", 0)),
        "added": int(payload.get("added", 0)),
        "removed": int(payload.get("removed", 0)),
        "modified": int(payload.get("modified", 0)),
    }


def _parse_warnings(summary_json: str | None) -> list[str]:
    if not summary_json:
        return []
    payload = json.loads(summary_json)
    return [str(item) for item in payload.get("warnings", [])]


def _has_ai_review_drafts(session: Session, compare_run_id: int) -> bool:
    statement = (
        select(AIReviewDraft.id)
        .join(ChangeItem, ChangeItem.id == AIReviewDraft.change_item_id)
        .where(ChangeItem.compare_run_id == compare_run_id)
        .limit(1)
    )
    return session.scalar(statement) is not None


def _impact_summary_ready(session: Session, compare_run_id: int) -> bool:
    statement = (
        select(ChangeItemRequirementLink.id)
        .join(ChangeItem, ChangeItem.id == ChangeItemRequirementLink.change_item_id)
        .where(ChangeItem.compare_run_id == compare_run_id)
        .limit(1)
    )
    return session.scalar(statement) is not None


def _load_active_job_item_statuses(session: Session, compare_run_id: int) -> dict[int, str]:
    active_job = session.scalar(
        select(AIBatchJob)
        .where(AIBatchJob.compare_run_id == compare_run_id, AIBatchJob.status.in_(("queued", "running")))
        .order_by(AIBatchJob.id.desc())
    )
    if active_job is None:
        return {}

    items = list(
        session.scalars(select(AIBatchJobItem).where(AIBatchJobItem.job_id == active_job.id))
    )
    return {item.change_item_id: item.status for item in items}


def _resolve_ai_generation_status(change_item: ChangeItem, active_job_item_status: str | None) -> str:
    if change_item.ai_review_draft is not None:
        return change_item.ai_review_draft.generation_status
    if active_job_item_status in {"queued", "running"}:
        return "pending"
    if active_job_item_status in {"generated", "failed"}:
        return active_job_item_status
    return "not_requested"


def _build_sort_key(change_item: ChangeItem) -> str:
    anchor_block = change_item.target_block or change_item.source_block
    if anchor_block is None:
        return f"9999:999999:999999:{change_item.id:08d}"
    return (
        f"{anchor_block.surface.logical_order_index:04d}:"
        f"{anchor_block.surface_order_index:06d}:"
        f"{0 if change_item.target_block_id is not None else 1:01d}:"
        f"{change_item.id:08d}"
    )


def _normalize_optional_text(value: str | None) -> str:
    return " ".join(nfc(value).split()).strip().lower()


def _normalize_json_strings_nfc(value: object) -> object:
    if isinstance(value, str):
        return nfc(value)
    if isinstance(value, list):
        return [_normalize_json_strings_nfc(item) for item in value]
    if isinstance(value, dict):
        return {
            nfc(key) if isinstance(key, str) else key: _normalize_json_strings_nfc(item)
            for key, item in value.items()
        }
    return value


def _table_row_compare_signature(content: str | None) -> str:
    normalized = nfc(content)
    if not normalized:
        return ""
    try:
        payload = json.loads(normalized)
    except ValueError:
        return normalized
    return json.dumps(
        _normalize_json_strings_nfc(payload),
        separators=(",", ":"),
        ensure_ascii=True,
    )


def _escape_like_pattern(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _sorted_partition_keys(partition_keys: set[tuple[str, str]]) -> list[tuple[str, str]]:
    return sorted(partition_keys, key=lambda item: (item[0], item[1]))


def _sorted_rows(rows: list[DocumentTableRow]) -> list[DocumentTableRow]:
    return sorted(rows, key=lambda row: row.row_index)


def _canonical_header_family(header_text: str | None) -> str | None:
    normalized = _normalize_optional_text(header_text)
    for family, aliases in _KEY_FAMILY_ALIASES.items():
        if normalized in aliases:
            return family
    return None


def _row_cells(row: DocumentTableRow) -> list[dict[str, object]]:
    payload = json.loads(row.structured_row_json)
    return list(payload.get("cells", []))


def _row_value(row: DocumentTableRow, column_key: str) -> str:
    for cell in _row_cells(row):
        if cell["column_key"] == column_key:
            return _cell_compare_value(cell)
    return ""


def _non_empty_row_values(rows: list[DocumentTableRow], column_key: str) -> list[str]:
    return [value for value in (_row_value(row, column_key) for row in rows) if value]


def _cell_compare_value(cell: dict[str, object] | None) -> str:
    if cell is None:
        return ""
    normalized_value = nfc(str(cell.get("normalized_value") or ""))
    if normalized_value == "__EMPTY__":
        return ""
    return normalized_value
