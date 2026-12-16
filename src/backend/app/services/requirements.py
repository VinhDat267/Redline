from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Document, Requirement
from app.schemas.requirement import RequirementCreate, RequirementUpdate
from app.services.db_errors import is_unique_constraint_violation
from app.services.projects import get_project_or_404


def list_requirements(
    session: Session,
    project_id: int,
    *,
    status: str | None = None,
    limit: int | None = None,
    offset: int = 0,
) -> list[Requirement]:
    stmt = (
        select(Requirement)
        .join(Document, Requirement.document_id == Document.id)
        .where(Document.project_id == project_id)
    )
    if status:
        stmt = stmt.where(Requirement.status == status)
    stmt = stmt.order_by(Requirement.id)
    if offset:
        stmt = stmt.offset(offset)
    if limit is not None:
        stmt = stmt.limit(limit)
    return list(session.scalars(stmt))


def count_requirements(
    session: Session,
    project_id: int,
    *,
    status: str | None = None,
) -> int:
    stmt = (
        select(func.count(Requirement.id))
        .join(Document, Requirement.document_id == Document.id)
        .where(Document.project_id == project_id)
    )
    if status:
        stmt = stmt.where(Requirement.status == status)
    return int(session.scalar(stmt) or 0)


def get_requirement_or_404(session: Session, requirement_id: int) -> Requirement:
    requirement = session.get(Requirement, requirement_id)
    if requirement is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Requirement not found")
    return requirement


def create_requirement(session: Session, project_id: int, payload: RequirementCreate) -> Requirement:
    get_project_or_404(session, project_id)
    document = session.get(Document, payload.document_id)
    if document is None or document.project_id != project_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Document does not belong to project")

    data = payload.model_dump()
    if not (data.get("status") or "").strip():
        data["status"] = "active"
    requirement = Requirement(**data)
    session.add(requirement)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        if is_unique_constraint_violation(
            exc,
            constraint_name="uq_requirement_code",
            table_name="requirements",
            columns=("document_id", "requirement_code"),
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Requirement code already exists",
            ) from exc
        raise
    session.refresh(requirement)
    return requirement


def update_requirement(session: Session, requirement: Requirement, payload: RequirementUpdate) -> Requirement:
    updates = payload.model_dump(exclude_unset=True)
    if "title" in updates and updates["title"] is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Title cannot be null",
        )
    for field_name, value in updates.items():
        setattr(requirement, field_name, value)
    session.add(requirement)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        if is_unique_constraint_violation(
            exc,
            constraint_name="uq_requirement_code",
            table_name="requirements",
            columns=("document_id", "requirement_code"),
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Requirement code already exists",
            ) from exc
        raise
    session.refresh(requirement)
    return requirement


def delete_requirement(session: Session, requirement: Requirement) -> None:
    session.delete(requirement)
    session.commit()
