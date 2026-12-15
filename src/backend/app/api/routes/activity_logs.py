from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user, get_db_session
from app.models import User
from app.schemas.pagination import DEFAULT_FEED_LIMIT, MAX_PAGE_LIMIT, build_pagination_meta
from app.services import activity_logs as activity_log_service
from app.services import project_access as project_access_service


router = APIRouter(tags=["activity-logs"], dependencies=[Depends(get_current_user)])


@router.get("/projects/{project_id}/activity-logs")
def list_project_activity_logs(
    project_id: int,
    limit: int = Query(DEFAULT_FEED_LIMIT, ge=1, le=MAX_PAGE_LIMIT),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(get_current_user),
    database: Session = Depends(get_db_session),
):
    project_access_service.ensure_project_access_or_404(database, project_id, current_user.id)
    total = activity_log_service.count_activity_logs(database, project_id)
    logs = activity_log_service.list_activity_logs(database, project_id, limit=limit, offset=offset)
    return {
        "data": logs,
        "meta": build_pagination_meta(total=total, count=len(logs), limit=limit, offset=offset),
    }
