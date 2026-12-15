from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user, get_db_session
from app.models import User
from app.schemas.pagination import MAX_PAGE_LIMIT, build_pagination_meta
from app.schemas.requirement import RequirementCreate, RequirementRead, RequirementUpdate
from app.services import project_access as project_access_service
from app.services import requirements as requirement_service
from app.services.project_events import (
    get_event_broker, ProjectEvent,
    EVENT_REQUIREMENT_CREATED, EVENT_REQUIREMENT_UPDATED, EVENT_REQUIREMENT_DELETED,
)
from app.services import notifications as notification_service
from app.services.notifications import (
    NOTIF_REQUIREMENT_CREATED,
    NOTIF_REQUIREMENT_UPDATED,
    NOTIF_REQUIREMENT_DELETED,
)


router = APIRouter(tags=["requirements"], dependencies=[Depends(get_current_user)])


@router.get("/projects/{project_id}/requirements")
def list_requirements(
    project_id: int,
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int | None = Query(default=None, ge=1, le=MAX_PAGE_LIMIT),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    database: Session = Depends(get_db_session),
):
    project_access_service.ensure_project_access_or_404(database, project_id, current_user.id)
    total = requirement_service.count_requirements(database, project_id, status=status_filter)
    requirements = requirement_service.list_requirements(
        database, project_id, status=status_filter, limit=limit, offset=offset
    )
    return {
        "data": [RequirementRead.model_validate(requirement).model_dump(mode="json") for requirement in requirements],
        "meta": build_pagination_meta(total=total, count=len(requirements), limit=limit, offset=offset),
    }


@router.post("/projects/{project_id}/requirements", status_code=status.HTTP_201_CREATED)
def create_requirement(
    project_id: int,
    payload: RequirementCreate,
    current_user: User = Depends(get_current_user),
    database: Session = Depends(get_db_session),
):
    project = project_access_service.ensure_project_access_or_404(database, project_id, current_user.id, minimum_role=project_access_service.PROJECT_ROLE_EDITOR)
    project_name = project.name
    requirement = requirement_service.create_requirement(database, project_id, payload)
    notification_service.notify_project_members(
        database, project_id, current_user.id,
        notification_type=NOTIF_REQUIREMENT_CREATED,
        title=f"New obligation \"{requirement.requirement_code}\" created",
        body=f"{current_user.display_name} added a new compliance obligation \"{requirement.title}\".",
        project_name=project_name,
        actor_display_name=current_user.display_name,
    )
    event = ProjectEvent(
        event_type=EVENT_REQUIREMENT_CREATED,
        project_id=project_id,
        data={"requirement_code": requirement.requirement_code, "title": requirement.title},
        actor_user_id=current_user.id,
        actor_display_name=current_user.display_name,
    )
    database.commit()
    get_event_broker().publish(event)

    return {"data": RequirementRead.model_validate(requirement).model_dump(mode="json")}


@router.get("/requirements/{requirement_id}")
def get_requirement(
    requirement_id: int,
    current_user: User = Depends(get_current_user),
    database: Session = Depends(get_db_session),
):
    requirement = project_access_service.ensure_requirement_access_or_404(database, requirement_id, current_user.id)
    return {"data": RequirementRead.model_validate(requirement).model_dump(mode="json")}


@router.patch("/requirements/{requirement_id}")
def update_requirement(
    requirement_id: int,
    payload: RequirementUpdate,
    current_user: User = Depends(get_current_user),
    database: Session = Depends(get_db_session),
):
    requirement = project_access_service.ensure_requirement_access_or_404(database, requirement_id, current_user.id, minimum_role=project_access_service.PROJECT_ROLE_EDITOR)
    project_id = requirement.document.project_id
    project_name = requirement.document.project.name
    requirement = requirement_service.update_requirement(database, requirement, payload)
    notification_service.notify_project_members(
        database, project_id, current_user.id,
        notification_type=NOTIF_REQUIREMENT_UPDATED,
        title=f"Obligation \"{requirement.requirement_code}\" updated",
        body=f"{current_user.display_name} modified the compliance obligation details.",
        project_name=project_name,
        actor_display_name=current_user.display_name,
    )
    event = ProjectEvent(
        event_type=EVENT_REQUIREMENT_UPDATED,
        project_id=project_id,
        data={"requirement_code": requirement.requirement_code, "title": requirement.title},
        actor_user_id=current_user.id,
        actor_display_name=current_user.display_name,
    )
    database.commit()
    get_event_broker().publish(event)

    return {"data": RequirementRead.model_validate(requirement).model_dump(mode="json")}


@router.delete("/requirements/{requirement_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_requirement(
    requirement_id: int,
    current_user: User = Depends(get_current_user),
    database: Session = Depends(get_db_session),
):
    requirement = project_access_service.ensure_requirement_access_or_404(database, requirement_id, current_user.id, minimum_role=project_access_service.PROJECT_ROLE_EDITOR)
    project_id = requirement.document.project_id
    project_name = requirement.document.project.name
    req_code = requirement.requirement_code
    req_title = requirement.title

    requirement_service.delete_requirement(database, requirement)

    notification_service.notify_project_members(
        database, project_id, current_user.id,
        notification_type=NOTIF_REQUIREMENT_DELETED,
        title=f"Obligation \"{req_code}\" removed",
        body=f"{current_user.display_name} deleted the obligation \"{req_title}\".",
        project_name=project_name,
        actor_display_name=current_user.display_name,
    )
    event = ProjectEvent(
        event_type=EVENT_REQUIREMENT_DELETED,
        project_id=project_id,
        data={"requirement_code": req_code},
        actor_user_id=current_user.id,
        actor_display_name=current_user.display_name,
    )
    database.commit()
    get_event_broker().publish(event)

    return Response(status_code=status.HTTP_204_NO_CONTENT)

