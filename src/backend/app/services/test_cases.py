from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import TestCase
from app.schemas.test_case import TestCaseCreate, TestCaseUpdate
from app.services.db_errors import is_unique_constraint_violation
from app.services.projects import get_project_or_404


def list_test_cases(
    session: Session,
    project_id: int,
    *,
    status: str | None = None,
    limit: int | None = None,
    offset: int = 0,
) -> list[TestCase]:
    stmt = select(TestCase).where(TestCase.project_id == project_id)
    if status:
        stmt = stmt.where(TestCase.status == status)
    stmt = stmt.order_by(TestCase.id)
    if offset:
        stmt = stmt.offset(offset)
    if limit is not None:
        stmt = stmt.limit(limit)
    return list(session.scalars(stmt))


def count_test_cases(
    session: Session,
    project_id: int,
    *,
    status: str | None = None,
) -> int:
    stmt = select(func.count(TestCase.id)).where(TestCase.project_id == project_id)
    if status:
        stmt = stmt.where(TestCase.status == status)
    return int(session.scalar(stmt) or 0)


def get_test_case_or_404(session: Session, test_case_id: int) -> TestCase:
    test_case = session.get(TestCase, test_case_id)
    if test_case is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Test case not found")
    return test_case


def create_test_case(session: Session, project_id: int, payload: TestCaseCreate) -> TestCase:
    get_project_or_404(session, project_id)
    test_case = TestCase(project_id=project_id, **payload.model_dump())
    session.add(test_case)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        if is_unique_constraint_violation(
            exc,
            constraint_name="uq_test_case_code",
            table_name="test_cases",
            columns=("project_id", "test_case_code"),
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Test case code already exists",
            ) from exc
        raise
    session.refresh(test_case)
    return test_case


def update_test_case(session: Session, test_case: TestCase, payload: TestCaseUpdate) -> TestCase:
    updates = payload.model_dump(exclude_unset=True)
    if "title" in updates and updates["title"] is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Title cannot be null",
        )
    for field_name, value in updates.items():
        setattr(test_case, field_name, value)
    session.add(test_case)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        if is_unique_constraint_violation(
            exc,
            constraint_name="uq_test_case_code",
            table_name="test_cases",
            columns=("project_id", "test_case_code"),
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Test case code already exists",
            ) from exc
        raise
    session.refresh(test_case)
    return test_case


def delete_test_case(session: Session, test_case: TestCase) -> None:
    session.delete(test_case)
    session.commit()
