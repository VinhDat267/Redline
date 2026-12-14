from __future__ import annotations

from contextlib import contextmanager
from functools import lru_cache
from io import BytesIO
import logging
from pathlib import Path, PurePosixPath, PureWindowsPath
from tempfile import NamedTemporaryFile
from typing import Iterator
from urllib.parse import quote

from fastapi import HTTPException, UploadFile, status

from app.core.config import BACKEND_ROOT, settings


UPLOAD_CHUNK_BYTES = 1024 * 1024
logger = logging.getLogger(__name__)


def uploads_root() -> Path:
    return Path(settings.uploads_dir)


def uses_object_storage() -> bool:
    return settings.upload_storage_backend == "object"


def to_stored_upload_path(file_path: Path) -> str:
    return file_path.relative_to(uploads_root()).as_posix()


def normalize_stored_upload_path(stored_path: str) -> str:
    normalized = stored_path.replace("\\", "/").lstrip("/")
    parts = normalized.split("/")
    if not normalized or any(part in {"", ".", ".."} for part in parts):
        raise ValueError("stored upload path cannot be empty or contain traversal segments")
    return normalized


def store_upload_file(
    upload_file: UploadFile,
    stored_path: str,
    *,
    max_bytes: int,
    content_type: str | None = None,
    limit_error_prefix: str = "Upload",
    expected_magic_prefix: bytes | None = None,
    reject_empty: bool = False,
    magic_error_message: str = "Uploaded file content does not match the file extension",
) -> str:
    normalized_path = normalize_stored_upload_path(stored_path)
    if uses_object_storage():
        payload = _read_upload_file_with_limit(
            upload_file,
            max_bytes,
            limit_error_prefix=limit_error_prefix,
            expected_magic_prefix=expected_magic_prefix,
            reject_empty=reject_empty,
            magic_error_message=magic_error_message,
        )
        return store_bytes(normalized_path, payload, content_type=content_type)

    target_path = uploads_root() / normalized_path
    target_path.parent.mkdir(parents=True, exist_ok=True)
    _copy_upload_file_with_limit(
        upload_file,
        target_path,
        max_bytes=max_bytes,
        limit_error_prefix=limit_error_prefix,
        expected_magic_prefix=expected_magic_prefix,
        reject_empty=reject_empty,
        magic_error_message=magic_error_message,
    )
    return to_stored_upload_path(target_path)


def store_bytes(stored_path: str, payload: bytes, *, content_type: str | None = None) -> str:
    normalized_path = normalize_stored_upload_path(stored_path)
    if uses_object_storage():
        put_kwargs: dict[str, object] = {
            "Bucket": _object_storage_bucket(),
            "Key": normalized_path,
            "Body": payload,
        }
        if content_type is not None:
            put_kwargs["ContentType"] = content_type
        _build_object_storage_client().put_object(**put_kwargs)
        return normalized_path

    target_path = uploads_root() / normalized_path
    target_path.parent.mkdir(parents=True, exist_ok=True)
    target_path.write_bytes(payload)
    return to_stored_upload_path(target_path)


def delete_stored_upload(stored_path: str | None) -> None:
    if not stored_path:
        return
    if uses_object_storage():
        normalized_path = normalize_stored_upload_path(stored_path)
        try:
            _build_object_storage_client().delete_object(
                Bucket=_object_storage_bucket(),
                Key=normalized_path,
            )
        except Exception as exc:
            logger.warning(
                "Failed to delete object storage upload at %s (%s)",
                normalized_path,
                type(exc).__name__,
            )
    try:
        local_path = resolve_stored_upload_path(stored_path)
        local_path.unlink(missing_ok=True)
    except (OSError, ValueError) as exc:
        logger.warning(
            "Failed to delete local upload at %s (%s)",
            stored_path,
            type(exc).__name__,
        )


@contextmanager
def open_stored_upload_as_path(stored_path: str, *, suffix: str | None = None) -> Iterator[Path]:
    if not uses_object_storage():
        yield resolve_stored_upload_path(stored_path)
        return

    normalized_path = normalize_stored_upload_path(stored_path)
    suffix = suffix if suffix is not None else Path(normalized_path).suffix
    try:
        response = _build_object_storage_client().get_object(
            Bucket=_object_storage_bucket(),
            Key=normalized_path,
        )
    except Exception as exc:
        if _is_object_not_found_error(exc):
            raise FileNotFoundError(f"Stored upload not found: {normalized_path}") from exc
        raise
    body = response["Body"]
    payload = body.read()
    temporary_path: Path | None = None
    try:
        with NamedTemporaryFile(delete=False, suffix=suffix) as temp_file:
            temp_file.write(payload)
            temporary_path = Path(temp_file.name)
        yield temporary_path
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def read_stored_upload_bytes(stored_path: str) -> bytes:
    if uses_object_storage():
        normalized_path = normalize_stored_upload_path(stored_path)
        try:
            response = _build_object_storage_client().get_object(
                Bucket=_object_storage_bucket(),
                Key=normalized_path,
            )
        except Exception as exc:
            if _is_object_not_found_error(exc):
                raise FileNotFoundError(f"Stored upload not found: {normalized_path}") from exc
            raise
        return response["Body"].read()
    return resolve_stored_upload_path(stored_path).read_bytes()


def public_url_for_stored_upload(stored_path: str) -> str | None:
    if not uses_object_storage() or not settings.object_storage_public_base_url:
        return None
    normalized_path = normalize_stored_upload_path(stored_path)
    escaped_path = quote(normalized_path, safe="/")
    return f"{settings.object_storage_public_base_url.rstrip('/')}/{escaped_path}"


def resolve_stored_upload_path(stored_path: str) -> Path:
    if not stored_path or not stored_path.strip():
        raise ValueError("stored upload path cannot be empty")
    if (
        stored_path.startswith(("/", "\\"))
        or Path(stored_path).is_absolute()
        or PurePosixPath(stored_path).is_absolute()
        or PureWindowsPath(stored_path).is_absolute()
        or bool(PureWindowsPath(stored_path).drive)
    ):
        raise ValueError("stored upload path must be relative")

    normalized = stored_path.replace("\\", "/")
    parts = normalized.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        raise ValueError("stored upload path cannot contain traversal segments")

    root = uploads_root().resolve()
    file_path = Path(*parts)
    uploads_candidate = (root / file_path).resolve()
    if not uploads_candidate.is_relative_to(root) or uploads_candidate == root:
        raise ValueError("stored upload path escapes uploads root")

    if uploads_candidate.exists():
        return uploads_candidate

    # Backward compatibility for rows written before file_path was stored
    # relative to REDLINE_UPLOADS_DIR (only when it resolves inside uploads_root).
    if parts[0] == "uploads" and len(parts) > 1:
        legacy_candidate = (BACKEND_ROOT / file_path).resolve()
        if legacy_candidate.is_relative_to(root) and legacy_candidate != root:
            return legacy_candidate

    return uploads_candidate


def _validate_upload_header(
    header_bytes: bytes,
    *,
    reject_empty: bool,
    expected_magic_prefix: bytes | None,
    magic_error_message: str,
) -> None:
    if reject_empty and not header_bytes:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Uploaded file cannot be empty",
        )
    if expected_magic_prefix is not None and not header_bytes.startswith(expected_magic_prefix):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=magic_error_message,
        )


def _copy_upload_file_with_limit(
    upload_file: UploadFile,
    target_path: Path,
    *,
    max_bytes: int,
    limit_error_prefix: str,
    expected_magic_prefix: bytes | None = None,
    reject_empty: bool = False,
    magic_error_message: str = "Uploaded file content does not match the file extension",
) -> None:
    bytes_written = 0
    header_probe = bytearray()
    header_checked = False
    min_probe_bytes = len(expected_magic_prefix) if expected_magic_prefix is not None else 1
    try:
        with target_path.open("wb") as output_stream:
            while True:
                chunk = upload_file.file.read(UPLOAD_CHUNK_BYTES)
                if not chunk:
                    break
                bytes_written += len(chunk)
                if bytes_written > max_bytes:
                    raise HTTPException(
                        status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                        detail=f"{limit_error_prefix} must be smaller than {max_bytes // (1024 * 1024)} MB.",
                    )
                if not header_checked:
                    header_probe.extend(chunk[: max(0, min_probe_bytes - len(header_probe))])
                    if len(header_probe) >= min_probe_bytes:
                        _validate_upload_header(
                            bytes(header_probe),
                            reject_empty=reject_empty,
                            expected_magic_prefix=expected_magic_prefix,
                            magic_error_message=magic_error_message,
                        )
                        header_checked = True
                output_stream.write(chunk)
        if not header_checked:
            _validate_upload_header(
                bytes(header_probe),
                reject_empty=reject_empty,
                expected_magic_prefix=expected_magic_prefix,
                magic_error_message=magic_error_message,
            )
    except Exception:
        target_path.unlink(missing_ok=True)
        raise


def _read_upload_file_with_limit(
    upload_file: UploadFile,
    max_bytes: int,
    *,
    limit_error_prefix: str,
    expected_magic_prefix: bytes | None = None,
    reject_empty: bool = False,
    magic_error_message: str = "Uploaded file content does not match the file extension",
) -> bytes:
    buffer = BytesIO()
    bytes_read = 0
    header_probe = bytearray()
    header_checked = False
    min_probe_bytes = len(expected_magic_prefix) if expected_magic_prefix is not None else 1
    while True:
        chunk = upload_file.file.read(UPLOAD_CHUNK_BYTES)
        if not chunk:
            break
        bytes_read += len(chunk)
        if bytes_read > max_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail=f"{limit_error_prefix} must be smaller than {max_bytes // (1024 * 1024)} MB.",
            )
        if not header_checked:
            header_probe.extend(chunk[: max(0, min_probe_bytes - len(header_probe))])
            if len(header_probe) >= min_probe_bytes:
                _validate_upload_header(
                    bytes(header_probe),
                    reject_empty=reject_empty,
                    expected_magic_prefix=expected_magic_prefix,
                    magic_error_message=magic_error_message,
                )
                header_checked = True
        buffer.write(chunk)
    if not header_checked:
        _validate_upload_header(
            bytes(header_probe),
            reject_empty=reject_empty,
            expected_magic_prefix=expected_magic_prefix,
            magic_error_message=magic_error_message,
        )
    return buffer.getvalue()


def _object_storage_bucket() -> str:
    if not settings.object_storage_bucket:
        raise RuntimeError("REDLINE_OBJECT_STORAGE_BUCKET is not configured")
    return settings.object_storage_bucket


def _is_object_not_found_error(exc: Exception) -> bool:
    response = getattr(exc, "response", None)
    if not isinstance(response, dict):
        return False
    error = response.get("Error")
    if isinstance(error, dict):
        code = str(error.get("Code") or "").strip()
        if code in {"NoSuchKey", "404", "NotFound"}:
            return True
    metadata = response.get("ResponseMetadata")
    if isinstance(metadata, dict) and metadata.get("HTTPStatusCode") == 404:
        return True
    return False


@lru_cache(maxsize=8)
def _cached_object_storage_client(
    endpoint_url: str | None,
    access_key_id: str | None,
    secret_access_key: str | None,
    region_name: str | None,
):
    try:
        import boto3
        from botocore.config import Config
    except ImportError as exc:  # pragma: no cover - deployment dependency guard
        raise RuntimeError("boto3 is required for REDLINE_UPLOAD_STORAGE_BACKEND=object") from exc

    return boto3.client(
        "s3",
        endpoint_url=endpoint_url,
        aws_access_key_id=access_key_id,
        aws_secret_access_key=secret_access_key,
        region_name=region_name,
        config=Config(
            s3={"addressing_style": "path"},
            connect_timeout=5,
            read_timeout=30,
            retries={"max_attempts": 3},
        ),
    )


def _build_object_storage_client():
    return _cached_object_storage_client(
        settings.object_storage_endpoint,
        settings.object_storage_access_key_id,
        settings.object_storage_secret_access_key,
        settings.object_storage_region,
    )
