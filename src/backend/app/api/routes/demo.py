from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user, get_db_session
from app.core.config import settings
from app.models import User
from app.schemas.project import ProjectRead
from app.services import ai_rate_limit
from app.services import demo as demo_service
from app.services import projects as project_service


router = APIRouter(tags=["demo"])


@router.post("/demo/seed")
def seed_demo_workspace(
    current_user: User = Depends(get_current_user),
    database: Session = Depends(get_db_session),
):
    if not settings.demo_seed_is_enabled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Demo workspace seeding is disabled",
        )
    ai_rate_limit.enforce_demo_seed_rate_limit(database, current_user.id)
    payload = demo_service.seed_demo_workspace(database, current_user)
    project_data = ProjectRead.model_validate(payload["project"]).model_dump(mode="json")
    project_data["document_count"] = project_service.count_project_documents(database, payload["project"].id)
    return {
        "data": {
            "project": project_data,
            "documents_seeded": payload["documents_seeded"],
            "versions_seeded": payload["versions_seeded"],
        }
    }
