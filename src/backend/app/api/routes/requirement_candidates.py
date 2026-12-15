from fastapi import APIRouter, Depends, Query, Request, Response, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user, get_db_session
from app.models import User
from app.schemas.ai_task_job import AITaskJobRead
from app.schemas.requirement_candidate import (
    RequirementCandidateGenerateRequest,
    RequirementCandidateGenerationRead,
    RequirementCandidateListRead,
    RequirementCandidateRead,
    RequirementCandidateRejectRequest,
)
from app.services import ai_rate_limit
from app.services import ai_task_jobs as ai_task_job_service
from app.services import project_access as project_access_service
from app.services import requirement_candidates as candidate_service


router = APIRouter(tags=["requirement-candidates"], dependencies=[Depends(get_current_user)])


@router.get("/document-versions/{version_id}/requirement-candidates")
def list_requirement_candidates(
    version_id: int,
    current_user: User = Depends(get_current_user),
    database: Session = Depends(get_db_session),
):
    version = project_access_service.ensure_document_version_access_or_404(database, version_id, current_user.id)
    result = candidate_service.list_requirement_candidates(database, version)
    return {"data": RequirementCandidateListRead.model_validate(result).model_dump(mode="json")}


@router.post("/document-versions/{version_id}/requirement-candidates/generate")
def generate_requirement_candidates(
    request: Request,
    response: Response,
    version_id: int,
    payload: RequirementCandidateGenerateRequest,
    async_mode: bool = Query(default=False),
    current_user: User = Depends(get_current_user),
    database: Session = Depends(get_db_session),
):
    version = project_access_service.ensure_document_version_access_or_404(database, version_id, current_user.id, minimum_role=project_access_service.PROJECT_ROLE_EDITOR)
    ai_rate_limit.enforce_ai_requirement_extraction_rate_limit(database, current_user.id)
    if ai_task_job_service.prefers_async_execution(request, async_mode=async_mode):
        candidate_service._ensure_version_is_parsed(version)
        job = ai_task_job_service.enqueue_ai_task_job(
            database,
            project_id=version.document.project_id,
            task_type=ai_task_job_service.TASK_TYPE_REQUIREMENT_CANDIDATES,
            target_type=ai_task_job_service.TARGET_TYPE_DOCUMENT_VERSION,
            target_id=version_id,
            requested_by_user_id=current_user.id,
            payload={"force_regenerate": payload.force_regenerate},
        )
        database.commit()
        worker = getattr(request.app.state, "ai_batch_worker", None)
        if worker is not None:
            worker.wake()
        response.status_code = status.HTTP_202_ACCEPTED
        return {"data": AITaskJobRead.model_validate(job).model_dump(mode="json")}

    result = candidate_service.generate_requirement_candidates(
        database,
        version,
        force_regenerate=payload.force_regenerate,
    )
    return {"data": RequirementCandidateGenerationRead.model_validate(result).model_dump(mode="json")}


@router.post("/document-versions/{version_id}/requirement-candidates/jobs", status_code=status.HTTP_202_ACCEPTED)
def enqueue_requirement_candidates_job(
    request: Request,
    version_id: int,
    payload: RequirementCandidateGenerateRequest | None = None,
    current_user: User = Depends(get_current_user),
    database: Session = Depends(get_db_session),
):
    version = project_access_service.ensure_document_version_access_or_404(
        database,
        version_id,
        current_user.id,
        minimum_role=project_access_service.PROJECT_ROLE_EDITOR,
    )
    ai_rate_limit.enforce_ai_requirement_extraction_rate_limit(database, current_user.id)
    candidate_service._ensure_version_is_parsed(version)
    effective_payload = payload or RequirementCandidateGenerateRequest()
    job = ai_task_job_service.enqueue_ai_task_job(
        database,
        project_id=version.document.project_id,
        task_type=ai_task_job_service.TASK_TYPE_REQUIREMENT_CANDIDATES,
        target_type=ai_task_job_service.TARGET_TYPE_DOCUMENT_VERSION,
        target_id=version_id,
        requested_by_user_id=current_user.id,
        payload={"force_regenerate": effective_payload.force_regenerate},
    )
    database.commit()
    worker = getattr(request.app.state, "ai_batch_worker", None)
    if worker is not None:
        worker.wake()
    return {"data": AITaskJobRead.model_validate(job).model_dump(mode="json")}


@router.post("/requirement-candidates/{candidate_id}/accept")
def accept_requirement_candidate(
    candidate_id: int,
    current_user: User = Depends(get_current_user),
    database: Session = Depends(get_db_session),
):
    candidate = candidate_service.get_requirement_candidate_or_404(database, candidate_id)
    project_access_service.ensure_document_version_access_or_404(
        database,
        candidate.document_version_id,
        current_user.id,
        minimum_role=project_access_service.PROJECT_ROLE_EDITOR,
        not_found_detail="Requirement candidate not found",
    )
    candidate = candidate_service.accept_requirement_candidate(database, candidate)
    return {"data": RequirementCandidateRead.model_validate(candidate).model_dump(mode="json")}


@router.post("/requirement-candidates/{candidate_id}/reject")
def reject_requirement_candidate(
    candidate_id: int,
    payload: RequirementCandidateRejectRequest | None = None,
    current_user: User = Depends(get_current_user),
    database: Session = Depends(get_db_session),
):
    candidate = candidate_service.get_requirement_candidate_or_404(database, candidate_id)
    project_access_service.ensure_document_version_access_or_404(
        database,
        candidate.document_version_id,
        current_user.id,
        minimum_role=project_access_service.PROJECT_ROLE_EDITOR,
        not_found_detail="Requirement candidate not found",
    )
    candidate = candidate_service.reject_requirement_candidate(
        database,
        candidate,
        reason=payload.reason if payload is not None else None,
    )
    return {"data": RequirementCandidateRead.model_validate(candidate).model_dump(mode="json")}
