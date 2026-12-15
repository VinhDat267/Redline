from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user, get_db_session
from app.models import User
from app.schemas.ai_task_job import AITaskJobRead
from app.schemas.pagination import DEFAULT_FEED_LIMIT, MAX_PAGE_LIMIT, build_pagination_meta
from app.services import ai_task_jobs as ai_task_job_service
from app.services import project_access as project_access_service


router = APIRouter(tags=["ai-jobs"], dependencies=[Depends(get_current_user)])


@router.get("/ai-jobs/{job_id}")
def get_ai_task_job(
    job_id: int,
    current_user: User = Depends(get_current_user),
    database: Session = Depends(get_db_session),
):
    job = ai_task_job_service.get_ai_task_job_or_404(database, job_id)
    project_access_service.ensure_project_access_or_404(
        database,
        job.project_id,
        current_user.id,
        not_found_detail="AI job not found",
    )
    detail = ai_task_job_service.serialize_ai_task_job(job)
    return {"data": AITaskJobRead.model_validate(detail).model_dump(mode="json")}


@router.get("/projects/{project_id}/ai-jobs")
def list_project_ai_task_jobs(
    project_id: int,
    status_filter: str | None = Query(default=None, alias="status"),
    task_type: str | None = Query(default=None),
    limit: int = Query(default=DEFAULT_FEED_LIMIT, ge=1, le=MAX_PAGE_LIMIT),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    database: Session = Depends(get_db_session),
):
    project_access_service.ensure_project_access_or_404(database, project_id, current_user.id)
    total = ai_task_job_service.count_project_ai_task_jobs(
        database,
        project_id,
        status_filter=status_filter,
        task_type=task_type,
    )
    jobs = ai_task_job_service.list_project_ai_task_jobs(
        database,
        project_id,
        status_filter=status_filter,
        task_type=task_type,
        limit=limit,
        offset=offset,
    )
    return {
        "data": [AITaskJobRead.model_validate(item).model_dump(mode="json") for item in jobs],
        "meta": build_pagination_meta(total=total, limit=limit, offset=offset, count=len(jobs)),
    }
