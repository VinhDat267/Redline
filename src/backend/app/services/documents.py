from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.core.config import settings
from app.models import Document, DocumentVersion, User
from app.schemas.document import DocumentCreate, DocumentUpdate
from app.schemas.document_version import DocumentVersionUpdate
from app.services import document_parser
from app.services.db_errors import is_unique_constraint_violation
from app.services.upload_storage import (
    delete_stored_upload,
    resolve_stored_upload_path as resolve_stored_upload_path,
    store_upload_file,
)
from app.services.projects import get_project_or_404


_DOCUMENT_UPLOAD_SPECS: dict[str, tuple[str, bytes]] = {
    ".docx": (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        b"PK\x03\x04",
    ),
    ".pdf": ("application/pdf", b"%PDF-"),
}


def _sanitize_uploaded_filename(raw_filename: str | None, *, max_length: int = 255) -> str:
    cleaned = (raw_filename or "document-version.docx").replace("\\", "/").split("/")[-1]
    cleaned = "".join(ch for ch in cleaned if ord(ch) >= 32 and ch != "\x7f").strip()
    if not cleaned:
        cleaned = "document-version.docx"
    if len(cleaned) <= max_length:
        return cleaned
    path_obj = Path(cleaned)
    suffix = path_obj.suffix
    if suffix and len(suffix) < max_length:
        stem = path_obj.stem[: max_length - len(suffix)]
        if stem:
            return f"{stem}{suffix}"
    return cleaned[:max_length]


def list_documents(
    session: Session,
    project_id: int,
    *,
    document_type: str | None = None,
    limit: int | None = None,
    offset: int = 0,
) -> list[Document]:
    stmt = select(Document).where(Document.project_id == project_id)
    if document_type:
        stmt = stmt.where(Document.document_type == document_type)
    stmt = stmt.order_by(Document.id)
    if offset:
        stmt = stmt.offset(offset)
    if limit is not None:
        stmt = stmt.limit(limit)
    return list(session.scalars(stmt))


def count_documents(
    session: Session,
    project_id: int,
    *,
    document_type: str | None = None,
) -> int:
    stmt = select(func.count(Document.id)).where(Document.project_id == project_id)
    if document_type:
        stmt = stmt.where(Document.document_type == document_type)
    return int(session.scalar(stmt) or 0)


def get_document_or_404(session: Session, document_id: int) -> Document:
    document = session.get(Document, document_id)
    if document is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    return document


def create_document(session: Session, project_id: int, payload: DocumentCreate) -> Document:
    get_project_or_404(session, project_id)
    document = Document(
        project_id=project_id,
        title=payload.title,
        document_type=payload.document_type,
        description=payload.description,
    )
    session.add(document)
    session.commit()
    session.refresh(document)
    return document


def update_document(session: Session, document: Document, payload: DocumentUpdate) -> Document:
    updates = payload.model_dump(exclude_unset=True)
    if "title" in updates and updates["title"] is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Title cannot be null",
        )
    for field_name, value in updates.items():
        setattr(document, field_name, value)
    session.add(document)
    session.commit()
    session.refresh(document)
    return document


def delete_document(session: Session, document: Document) -> None:
    stored_paths = list(
        dict.fromkeys(
            file_path
            for file_path in session.scalars(
                select(DocumentVersion.file_path).where(DocumentVersion.document_id == document.id)
            )
            if file_path
        )
    )
    session.delete(document)
    try:
        session.commit()
    except Exception:
        session.rollback()
        raise
    for stored_path in stored_paths:
        delete_stored_upload(stored_path)


def list_document_versions(
    session: Session,
    document_id: int,
    *,
    parse_status: str | None = None,
    limit: int | None = None,
    offset: int = 0,
) -> list[DocumentVersion]:
    stmt = select(DocumentVersion).where(DocumentVersion.document_id == document_id)
    if parse_status:
        stmt = stmt.where(DocumentVersion.parse_status == parse_status)
    stmt = stmt.options(
        joinedload(DocumentVersion.uploaded_by),
        joinedload(DocumentVersion.active_parse_run),
    ).order_by(DocumentVersion.id)
    if offset:
        stmt = stmt.offset(offset)
    if limit is not None:
        stmt = stmt.limit(limit)
    return list(session.scalars(stmt))


def count_document_versions(
    session: Session,
    document_id: int,
    *,
    parse_status: str | None = None,
) -> int:
    stmt = select(func.count(DocumentVersion.id)).where(DocumentVersion.document_id == document_id)
    if parse_status:
        stmt = stmt.where(DocumentVersion.parse_status == parse_status)
    return int(session.scalar(stmt) or 0)


def get_document_version_or_404(session: Session, version_id: int) -> DocumentVersion:
    version = session.get(DocumentVersion, version_id)
    if version is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document version not found")
    return version


def create_document_version(
    session: Session,
    document_id: int,
    version_label: str,
    notes: str | None,
    actor_user_id: int | None,
    upload_file: UploadFile,
) -> DocumentVersion:
    VERSION_LABEL_MAX_LENGTH = 100
    FILE_NAME_MAX_LENGTH = 255

    get_document_or_404(session, document_id)

    if actor_user_id is not None and session.get(User, actor_user_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    normalized_label = version_label.strip()
    if not normalized_label:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Draft label is required",
        )
    if len(normalized_label) > VERSION_LABEL_MAX_LENGTH:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Draft label must be at most {VERSION_LABEL_MAX_LENGTH} characters (currently {len(normalized_label)})",
        )
    version_label = normalized_label

    original_name = _sanitize_uploaded_filename(
        upload_file.filename,
        max_length=FILE_NAME_MAX_LENGTH,
    )

    existing_version = session.scalar(
        select(DocumentVersion).where(
            DocumentVersion.document_id == document_id,
            DocumentVersion.version_label == version_label,
        )
    )
    if existing_version is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Version already exists")

    file_suffix = (Path(original_name).suffix or ".docx").lower()
    upload_spec = _DOCUMENT_UPLOAD_SPECS.get(file_suffix)
    if upload_spec is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Only .docx and .pdf files are supported",
        )
    server_content_type, expected_magic_prefix = upload_spec

    stored_path = f"document-{document_id}/{uuid4().hex}{file_suffix}"
    stored_path = store_upload_file(
        upload_file,
        stored_path,
        max_bytes=settings.document_upload_max_bytes,
        content_type=server_content_type,
        limit_error_prefix="Document upload",
        expected_magic_prefix=expected_magic_prefix,
        reject_empty=True,
        magic_error_message=f"Uploaded file content does not match {file_suffix} format",
    )

    version = DocumentVersion(
        document_id=document_id,
        version_label=version_label,
        file_name=original_name,
        file_path=stored_path,
        uploaded_by_user_id=actor_user_id,
        parse_status="pending",
        notes=notes,
    )
    session.add(version)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        delete_stored_upload(stored_path)
        if is_unique_constraint_violation(
            exc,
            constraint_name="uq_document_version_label",
            table_name="document_versions",
            columns=("document_id", "version_label"),
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Version already exists",
            ) from exc
        raise
    except Exception:
        session.rollback()
        delete_stored_upload(stored_path)
        raise
    session.refresh(version)
    return version


def update_document_version(
    session: Session,
    version: DocumentVersion,
    payload: DocumentVersionUpdate,
) -> DocumentVersion:
    updates = payload.model_dump(exclude_unset=True)
    if "version_label" in updates and updates["version_label"] is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Version label cannot be null",
        )

    next_version_label = updates.get("version_label")
    if next_version_label and next_version_label != version.version_label:
        existing_version = session.scalar(
            select(DocumentVersion).where(
                DocumentVersion.document_id == version.document_id,
                DocumentVersion.version_label == next_version_label,
                DocumentVersion.id != version.id,
            )
        )
        if existing_version is not None:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Version already exists")

    for field_name, value in updates.items():
        setattr(version, field_name, value)
    session.add(version)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        if is_unique_constraint_violation(
            exc,
            constraint_name="uq_document_version_label",
            table_name="document_versions",
            columns=("document_id", "version_label"),
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Version already exists",
            ) from exc
        raise
    session.refresh(version)
    return version


def delete_document_version(session: Session, version: DocumentVersion) -> None:
    stored_path = version.file_path
    session.delete(version)
    try:
        session.commit()
    except Exception:
        session.rollback()
        raise
    delete_stored_upload(stored_path)


def parse_document_version(session: Session, version: DocumentVersion) -> DocumentVersion:
    return document_parser.parse_document_version(session, version)
