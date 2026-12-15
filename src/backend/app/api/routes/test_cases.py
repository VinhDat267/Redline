from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user, get_db_session
from app.models import User
from app.schemas.pagination import MAX_PAGE_LIMIT, build_pagination_meta
from app.schemas.test_case import TestCaseCreate, TestCaseRead, TestCaseUpdate
from app.services import project_access as project_access_service
from app.services import test_cases as test_case_service
from app.services.project_events import (
    get_event_broker, ProjectEvent,
    EVENT_TEST_CASE_CREATED, EVENT_TEST_CASE_UPDATED, EVENT_TEST_CASE_DELETED,
)
from app.services import notifications as notification_service
from app.services.notifications import (
    NOTIF_TEST_CASE_CREATED,
    NOTIF_TEST_CASE_UPDATED,
    NOTIF_TEST_CASE_DELETED,
)


router = APIRouter(tags=["test-cases"], dependencies=[Depends(get_current_user)])


@router.get("/projects/{project_id}/test-cases")
def list_test_cases(
    project_id: int,
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int | None = Query(default=None, ge=1, le=MAX_PAGE_LIMIT),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    database: Session = Depends(get_db_session),
):
    project_access_service.ensure_project_access_or_404(database, project_id, current_user.id)
    total = test_case_service.count_test_cases(database, project_id, status=status_filter)
    test_cases = test_case_service.list_test_cases(
        database, project_id, status=status_filter, limit=limit, offset=offset
    )
    return {
        "data": [TestCaseRead.model_validate(test_case).model_dump(mode="json") for test_case in test_cases],
        "meta": build_pagination_meta(total=total, count=len(test_cases), limit=limit, offset=offset),
    }


@router.post("/projects/{project_id}/test-cases", status_code=status.HTTP_201_CREATED)
def create_test_case(
    project_id: int,
    payload: TestCaseCreate,
    current_user: User = Depends(get_current_user),
    database: Session = Depends(get_db_session),
):
    project = project_access_service.ensure_project_access_or_404(database, project_id, current_user.id, minimum_role=project_access_service.PROJECT_ROLE_EDITOR)
    project_name = project.name
    test_case = test_case_service.create_test_case(database, project_id, payload)
    notification_service.notify_project_members(
        database, project_id, current_user.id,
        notification_type=NOTIF_TEST_CASE_CREATED,
        title=f"New compliance check \"{test_case.test_case_code}\" created",
        body=f"{current_user.display_name} created check \"{test_case.title}\".",
        project_name=project_name,
        actor_display_name=current_user.display_name,
    )
    event = ProjectEvent(
        event_type=EVENT_TEST_CASE_CREATED,
        project_id=project_id,
        data={"test_case_code": test_case.test_case_code, "title": test_case.title},
        actor_user_id=current_user.id,
        actor_display_name=current_user.display_name,
    )
    database.commit()
    get_event_broker().publish(event)

    return {"data": TestCaseRead.model_validate(test_case).model_dump(mode="json")}


@router.get("/test-cases/{test_case_id}")
def get_test_case(
    test_case_id: int,
    current_user: User = Depends(get_current_user),
    database: Session = Depends(get_db_session),
):
    test_case = project_access_service.ensure_test_case_access_or_404(database, test_case_id, current_user.id)
    return {"data": TestCaseRead.model_validate(test_case).model_dump(mode="json")}


@router.patch("/test-cases/{test_case_id}")
def update_test_case(
    test_case_id: int,
    payload: TestCaseUpdate,
    current_user: User = Depends(get_current_user),
    database: Session = Depends(get_db_session),
):
    test_case = project_access_service.ensure_test_case_access_or_404(database, test_case_id, current_user.id, minimum_role=project_access_service.PROJECT_ROLE_EDITOR)
    project_name = test_case.project.name
    test_case = test_case_service.update_test_case(database, test_case, payload)
    notification_service.notify_project_members(
        database, test_case.project_id, current_user.id,
        notification_type=NOTIF_TEST_CASE_UPDATED,
        title=f"Compliance check \"{test_case.test_case_code}\" updated",
        body=f"{current_user.display_name} updated check details.",
        project_name=project_name,
        actor_display_name=current_user.display_name,
    )
    event = ProjectEvent(
        event_type=EVENT_TEST_CASE_UPDATED,
        project_id=test_case.project_id,
        data={"test_case_code": test_case.test_case_code, "title": test_case.title},
        actor_user_id=current_user.id,
        actor_display_name=current_user.display_name,
    )
    database.commit()
    get_event_broker().publish(event)

    return {"data": TestCaseRead.model_validate(test_case).model_dump(mode="json")}


@router.delete("/test-cases/{test_case_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_test_case(
    test_case_id: int,
    current_user: User = Depends(get_current_user),
    database: Session = Depends(get_db_session),
):
    test_case = project_access_service.ensure_test_case_access_or_404(database, test_case_id, current_user.id, minimum_role=project_access_service.PROJECT_ROLE_EDITOR)
    project_id = test_case.project_id
    project_name = test_case.project.name
    tc_code = test_case.test_case_code
    tc_title = test_case.title

    test_case_service.delete_test_case(database, test_case)

    notification_service.notify_project_members(
        database, project_id, current_user.id,
        notification_type=NOTIF_TEST_CASE_DELETED,
        title=f"Compliance check \"{tc_code}\" removed",
        body=f"{current_user.display_name} deleted check \"{tc_title}\".",
        project_name=project_name,
        actor_display_name=current_user.display_name,
    )
    event = ProjectEvent(
        event_type=EVENT_TEST_CASE_DELETED,
        project_id=project_id,
        data={"test_case_code": tc_code},
        actor_user_id=current_user.id,
        actor_display_name=current_user.display_name,
    )
    database.commit()
    get_event_broker().publish(event)

    return Response(status_code=status.HTTP_204_NO_CONTENT)

