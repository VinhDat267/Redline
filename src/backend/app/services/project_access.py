from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import set_committed_value

from app.models import AIBatchJob, ChangeItem, CompareRun, Document, DocumentVersion, Project, ProjectMember, Requirement, TestCase


ALLOWED_PROJECT_ROLES = ("owner", "admin", "editor", "reviewer", "viewer")
PROJECT_ADMIN_ROLES = {"owner", "admin"}

PROJECT_ROLE_VIEWER = "viewer"
PROJECT_ROLE_REVIEWER = "reviewer"
PROJECT_ROLE_EDITOR = "editor"
# Each role can do everything the roles below it can:
# viewer reads; reviewer also reviews changes, writes comments, generates AI review/summary
# drafts and uses contract chat; editor also creates, edits and deletes project content;
# admin also manages members and invitations; owner also deletes the project.
PROJECT_ROLE_RANKS = {"viewer": 0, "reviewer": 1, "editor": 2, "admin": 3, "owner": 4}


def normalize_project_role(role: str | None) -> str:
    return (role or "").strip().lower()


def list_projects_for_user(
    session: Session,
    user_id: int,
    *,
    limit: int | None = None,
    offset: int = 0,
) -> list[Project]:
    stmt = (
        select(Project)
        .join(ProjectMember, ProjectMember.project_id == Project.id)
        .where(ProjectMember.user_id == user_id)
        .order_by(Project.id)
    )
    if offset:
        stmt = stmt.offset(offset)
    if limit is not None:
        stmt = stmt.limit(limit)
    return list(session.scalars(stmt))


def count_projects_for_user(session: Session, user_id: int) -> int:
    return int(
        session.scalar(
            select(func.count(Project.id))
            .join(ProjectMember, ProjectMember.project_id == Project.id)
            .where(ProjectMember.user_id == user_id)
        )
        or 0
    )


def ensure_project_access_or_404(
    session: Session,
    project_id: int,
    user_id: int,
    *,
    minimum_role: str | None = None,
    not_found_detail: str = "Project not found",
) -> Project:
    """Return the project if the user is a member, else 404.

    With ``minimum_role``, members whose role ranks below it get 403 instead.
    """
    if minimum_role is not None:
        return ensure_project_role_or_403(
            session,
            project_id,
            user_id,
            minimum_role,
            not_found_detail=not_found_detail,
        )
    project = session.get(Project, project_id)
    if project is None or not _has_project_access(session, project_id, user_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=not_found_detail)
    return project


def get_project_roles_for_user(session: Session, user_id: int, project_ids: list[int]) -> dict[int, str]:
    if not project_ids:
        return {}
    rows = session.execute(
        select(ProjectMember.project_id, ProjectMember.role).where(
            ProjectMember.user_id == user_id,
            ProjectMember.project_id.in_(project_ids),
        )
    )
    return {project_id: normalize_project_role(role) for project_id, role in rows}


def project_role_rank(role: str | None) -> int:
    # Unknown or missing roles get the least privilege.
    return PROJECT_ROLE_RANKS.get(normalize_project_role(role), PROJECT_ROLE_RANKS[PROJECT_ROLE_VIEWER])


def ensure_project_role_or_403(
    session: Session,
    project_id: int,
    user_id: int,
    minimum_role: str,
    *,
    not_found_detail: str = "Project not found",
) -> Project:
    if minimum_role not in PROJECT_ROLE_RANKS:
        raise ValueError(f"Unknown project role: {minimum_role}")
    project, membership = _get_project_and_membership_or_404(
        session,
        project_id,
        user_id,
        not_found_detail=not_found_detail,
    )
    if project_role_rank(membership.role) < PROJECT_ROLE_RANKS[minimum_role]:
        current_role = normalize_project_role(membership.role) or PROJECT_ROLE_VIEWER
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                f"Your project role ({current_role}) cannot do this. "
                f"It requires the {minimum_role} role or higher."
            ),
        )
    return project


def _get_project_and_membership_or_404(
    session: Session,
    project_id: int,
    user_id: int,
    *,
    not_found_detail: str = "Project not found",
) -> tuple[Project, ProjectMember]:
    project = session.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=not_found_detail)

    membership = session.scalar(
        select(ProjectMember).where(
            ProjectMember.project_id == project_id,
            ProjectMember.user_id == user_id,
        )
    )
    if membership is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=not_found_detail)
    return project, membership


def get_project_membership_or_404(session: Session, project_id: int, user_id: int) -> ProjectMember:
    _, membership = _get_project_and_membership_or_404(session, project_id, user_id)
    return membership


def ensure_project_admin_or_403(session: Session, project_id: int, user_id: int) -> Project:
    project, membership = _get_project_and_membership_or_404(session, project_id, user_id)
    if not is_project_admin_role(membership.role):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Project admin access required")
    return project


def ensure_project_owner_or_403(session: Session, project_id: int, user_id: int) -> Project:
    project, membership = _get_project_and_membership_or_404(session, project_id, user_id)
    if normalize_project_role(membership.role) != "owner":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Project owner access required")
    return project


def is_project_admin_role(role: str | None) -> bool:
    return normalize_project_role(role) in PROJECT_ADMIN_ROLES


def ensure_document_access_or_404(
    session: Session,
    document_id: int,
    user_id: int,
    *,
    minimum_role: str | None = None,
    not_found_detail: str = "Document not found",
) -> Document:
    document = session.get(Document, document_id)
    if document is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=not_found_detail)
    project = ensure_project_access_or_404(
        session,
        document.project_id,
        user_id,
        minimum_role=minimum_role,
        not_found_detail=not_found_detail,
    )
    set_committed_value(document, "project", project)
    return document


def ensure_document_version_access_or_404(
    session: Session,
    version_id: int,
    user_id: int,
    *,
    minimum_role: str | None = None,
    not_found_detail: str = "Document version not found",
) -> DocumentVersion:
    version = session.get(DocumentVersion, version_id)
    if version is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=not_found_detail)
    document = ensure_document_access_or_404(
        session,
        version.document_id,
        user_id,
        minimum_role=minimum_role,
        not_found_detail=not_found_detail,
    )
    set_committed_value(version, "document", document)
    return version


def ensure_requirement_access_or_404(
    session: Session,
    requirement_id: int,
    user_id: int,
    *,
    minimum_role: str | None = None,
    not_found_detail: str = "Requirement not found",
) -> Requirement:
    requirement = session.get(Requirement, requirement_id)
    if requirement is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=not_found_detail)

    document = session.get(Document, requirement.document_id)
    if document is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=not_found_detail)

    project = ensure_project_access_or_404(
        session,
        document.project_id,
        user_id,
        minimum_role=minimum_role,
        not_found_detail=not_found_detail,
    )
    set_committed_value(document, "project", project)
    set_committed_value(requirement, "document", document)
    return requirement


def ensure_test_case_access_or_404(
    session: Session,
    test_case_id: int,
    user_id: int,
    *,
    minimum_role: str | None = None,
    not_found_detail: str = "Test case not found",
) -> TestCase:
    test_case = session.get(TestCase, test_case_id)
    if test_case is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=not_found_detail)
    project = ensure_project_access_or_404(
        session,
        test_case.project_id,
        user_id,
        minimum_role=minimum_role,
        not_found_detail=not_found_detail,
    )
    set_committed_value(test_case, "project", project)
    return test_case


def ensure_compare_run_access_or_404(
    session: Session,
    compare_run_id: int,
    user_id: int,
    *,
    minimum_role: str | None = None,
    not_found_detail: str = "Compare run not found",
) -> CompareRun:
    compare_run = session.get(CompareRun, compare_run_id)
    if compare_run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=not_found_detail)

    source_version = session.get(DocumentVersion, compare_run.source_version_id)
    if source_version is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=not_found_detail)

    document = ensure_document_access_or_404(
        session,
        source_version.document_id,
        user_id,
        minimum_role=minimum_role,
        not_found_detail=not_found_detail,
    )
    set_committed_value(source_version, "document", document)
    set_committed_value(compare_run, "source_version", source_version)
    return compare_run


def ensure_change_item_access_or_404(
    session: Session,
    change_item_id: int,
    user_id: int,
    *,
    minimum_role: str | None = None,
    not_found_detail: str = "Change item not found",
) -> ChangeItem:
    change_item = session.get(ChangeItem, change_item_id)
    if change_item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=not_found_detail)

    compare_run = session.get(CompareRun, change_item.compare_run_id)
    if compare_run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=not_found_detail)

    compare_run = ensure_compare_run_access_or_404(
        session,
        compare_run.id,
        user_id,
        minimum_role=minimum_role,
        not_found_detail=not_found_detail,
    )
    set_committed_value(change_item, "compare_run", compare_run)
    return change_item


def ensure_ai_batch_job_access_or_404(session: Session, job_id: int, user_id: int) -> AIBatchJob:
    job = session.get(AIBatchJob, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="AI batch job not found")

    ensure_compare_run_access_or_404(
        session,
        job.compare_run_id,
        user_id,
        not_found_detail="AI batch job not found",
    )
    return job


def _has_project_access(session: Session, project_id: int, user_id: int) -> bool:
    membership = (
        session.query(ProjectMember.id)
        .filter(ProjectMember.project_id == project_id, ProjectMember.user_id == user_id)
        .first()
    )
    return membership is not None
