from io import BytesIO
import logging
from pathlib import Path

import pytest

from app.core.config import settings
from app.services import upload_storage


class FakeObjectStorageClient:
    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], tuple[bytes, str | None]] = {}
        self.deleted: list[tuple[str, str]] = []

    def put_object(self, *, Bucket, Key, Body, ContentType=None):
        payload = Body.read() if hasattr(Body, "read") else Body
        self.objects[(Bucket, Key)] = (bytes(payload), ContentType)

    def get_object(self, *, Bucket, Key):
        payload, _content_type = self.objects[(Bucket, Key)]
        return {"Body": BytesIO(payload)}

    def delete_object(self, *, Bucket, Key):
        self.deleted.append((Bucket, Key))
        self.objects.pop((Bucket, Key), None)


def _enable_fake_object_storage(monkeypatch) -> FakeObjectStorageClient:
    fake_client = FakeObjectStorageClient()
    monkeypatch.setattr(settings, "upload_storage_backend", "object", raising=False)
    monkeypatch.setattr(settings, "object_storage_bucket", "redline-test", raising=False)
    monkeypatch.setattr(settings, "object_storage_endpoint", "https://storage.example.test", raising=False)
    monkeypatch.setattr(settings, "object_storage_access_key_id", "test-key", raising=False)
    monkeypatch.setattr(settings, "object_storage_secret_access_key", "test-secret", raising=False)
    monkeypatch.setattr(settings, "object_storage_region", "auto", raising=False)
    monkeypatch.setattr(settings, "object_storage_public_base_url", "https://cdn.example.test/redline", raising=False)
    monkeypatch.setattr(upload_storage, "_build_object_storage_client", lambda: fake_client)
    return fake_client


def test_object_storage_stores_deletes_and_opens_upload_as_temporary_file(monkeypatch):
    fake_client = _enable_fake_object_storage(monkeypatch)

    stored_path = upload_storage.store_bytes(
        "avatars/user-1/avatar.webp",
        b"avatar-bytes",
        content_type="image/webp",
    )

    assert stored_path == "avatars/user-1/avatar.webp"
    assert fake_client.objects[("redline-test", stored_path)] == (b"avatar-bytes", "image/webp")
    assert upload_storage.public_url_for_stored_upload(stored_path) == (
        "https://cdn.example.test/redline/avatars/user-1/avatar.webp"
    )

    with upload_storage.open_stored_upload_as_path(stored_path, suffix=".webp") as file_path:
        assert file_path.exists()
        assert file_path.read_bytes() == b"avatar-bytes"
        temp_path = Path(file_path)

    assert not temp_path.exists()

    upload_storage.delete_stored_upload(stored_path)

    assert fake_client.deleted == [("redline-test", stored_path)]
    assert ("redline-test", stored_path) not in fake_client.objects


@pytest.mark.parametrize(
    "stored_path",
    ["", "../secret.docx", "document-1/../secret.docx", "document-1//secret.docx", "document-1/./secret.docx"],
)
def test_stored_upload_path_rejects_traversal_segments(stored_path):
    with pytest.raises(ValueError, match="stored upload path"):
        upload_storage.normalize_stored_upload_path(stored_path)


def test_resolve_stored_upload_path_rejects_absolute_and_traversal_paths(monkeypatch, tmp_path):
    uploads_dir = tmp_path / "uploads"
    uploads_dir.mkdir()
    monkeypatch.setattr(settings, "upload_storage_backend", "local", raising=False)
    monkeypatch.setattr(settings, "uploads_dir", str(uploads_dir), raising=False)

    valid_file = uploads_dir / "doc-1" / "contract.docx"
    valid_file.parent.mkdir(parents=True)
    valid_file.write_bytes(b"valid")
    assert upload_storage.resolve_stored_upload_path("doc-1/contract.docx") == valid_file.resolve()

    outside_file = tmp_path / "outside.docx"
    outside_file.write_bytes(b"secret")

    for bad_path in (
        "",
        "   ",
        "/etc/passwd",
        "\\Windows\\win.ini",
        str(outside_file),
        str(valid_file),
        "../outside.docx",
        "doc-1/../../outside.docx",
        "doc-1\\..\\..\\outside.docx",
        "C:foo.txt",
    ):
        with pytest.raises(ValueError):
            upload_storage.resolve_stored_upload_path(bad_path)

    symlink_path = uploads_dir / "escape.docx"
    try:
        symlink_path.symlink_to(outside_file)
    except OSError:
        pass
    else:
        with pytest.raises(ValueError):
            upload_storage.resolve_stored_upload_path("escape.docx")


def test_object_avatar_route_requires_auth_and_redirects_to_public_storage_url(client, auth_headers, monkeypatch):
    _enable_fake_object_storage(monkeypatch)

    unauthed = client.get("/uploads/avatars/user-1/avatar.webp", follow_redirects=False)
    assert unauthed.status_code == 401

    response = client.get("/uploads/avatars/user-1/avatar.webp", headers=auth_headers, follow_redirects=False)
    assert response.status_code == 307
    assert response.headers["location"] == "https://cdn.example.test/redline/avatars/user-1/avatar.webp"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["content-security-policy"] == "default-src 'none'"
    assert response.headers["cache-control"] == "private"


def test_object_storage_client_is_cached_and_configured_with_timeouts_and_retries(monkeypatch):
    import boto3

    created_calls: list[dict[str, object]] = []

    def fake_boto_client(service_name, **kwargs):
        sentinel = object()
        created_calls.append({"service_name": service_name, "kwargs": kwargs, "client": sentinel})
        return sentinel

    monkeypatch.setattr(boto3, "client", fake_boto_client)
    monkeypatch.setattr(settings, "object_storage_endpoint", "https://s3.example.test", raising=False)
    monkeypatch.setattr(settings, "object_storage_access_key_id", "key-a", raising=False)
    monkeypatch.setattr(settings, "object_storage_secret_access_key", "secret-a", raising=False)
    monkeypatch.setattr(settings, "object_storage_region", "auto", raising=False)
    if hasattr(upload_storage, "_cached_object_storage_client"):
        upload_storage._cached_object_storage_client.cache_clear()

    first = upload_storage._build_object_storage_client()
    second = upload_storage._build_object_storage_client()

    assert first is second
    assert len(created_calls) == 1
    config = created_calls[0]["kwargs"]["config"]
    assert config.connect_timeout == 5
    assert config.read_timeout == 30
    assert config.retries == {"max_attempts": 3}

    monkeypatch.setattr(settings, "object_storage_access_key_id", "key-b", raising=False)
    third = upload_storage._build_object_storage_client()
    assert third is not first
    assert len(created_calls) == 2


def test_open_stored_upload_as_path_translates_s3_not_found_to_file_not_found(monkeypatch):
    from botocore.exceptions import ClientError

    class MissingObjectClient:
        def __init__(self, error_response):
            self._error_response = error_response

        def get_object(self, *, Bucket, Key):
            raise ClientError(self._error_response, "GetObject")

    monkeypatch.setattr(settings, "upload_storage_backend", "object", raising=False)
    monkeypatch.setattr(settings, "object_storage_bucket", "redline-test", raising=False)

    monkeypatch.setattr(
        upload_storage,
        "_build_object_storage_client",
        lambda: MissingObjectClient({"Error": {"Code": "NoSuchKey", "Message": "Not found"}}),
    )
    with pytest.raises(FileNotFoundError):
        with upload_storage.open_stored_upload_as_path("document-1/missing.docx"):
            pass

    monkeypatch.setattr(
        upload_storage,
        "_build_object_storage_client",
        lambda: MissingObjectClient({"Error": {"Code": "404"}, "ResponseMetadata": {"HTTPStatusCode": 404}}),
    )
    with pytest.raises(FileNotFoundError):
        with upload_storage.open_stored_upload_as_path("document-1/missing.docx"):
            pass

    monkeypatch.setattr(
        upload_storage,
        "_build_object_storage_client",
        lambda: MissingObjectClient({"Error": {"Code": "AccessDenied"}, "ResponseMetadata": {"HTTPStatusCode": 403}}),
    )
    with pytest.raises(ClientError):
        with upload_storage.open_stored_upload_as_path("document-1/forbidden.docx"):
            pass


def test_store_bytes_omits_none_content_type_in_object_storage(monkeypatch):
    recorded_kwargs: list[dict[str, object]] = []

    class StrictObjectClient:
        def put_object(self, **kwargs):
            if "ContentType" in kwargs and kwargs["ContentType"] is None:
                raise TypeError("ParamValidationError: ContentType must not be None")
            recorded_kwargs.append(kwargs)

    monkeypatch.setattr(settings, "upload_storage_backend", "object", raising=False)
    monkeypatch.setattr(settings, "object_storage_bucket", "redline-test", raising=False)
    monkeypatch.setattr(upload_storage, "_build_object_storage_client", lambda: StrictObjectClient())

    stored_path = upload_storage.store_bytes("document-1/test.docx", b"PK\x03\x04test", content_type=None)
    assert stored_path == "document-1/test.docx"
    assert len(recorded_kwargs) == 1
    assert "ContentType" not in recorded_kwargs[0]


def test_delete_stored_upload_logs_warning_when_object_delete_fails(monkeypatch, caplog):
    class FailingDeleteObjectClient(FakeObjectStorageClient):
        def delete_object(self, *, Bucket, Key):
            raise RuntimeError("object storage unavailable")

    failing_client = FailingDeleteObjectClient()
    monkeypatch.setattr(settings, "upload_storage_backend", "object", raising=False)
    monkeypatch.setattr(settings, "object_storage_bucket", "redline-test", raising=False)
    monkeypatch.setattr(upload_storage, "_build_object_storage_client", lambda: failing_client)

    with caplog.at_level(logging.WARNING, logger="app.services.upload_storage"):
        upload_storage.delete_stored_upload("document-1/contract.docx")

    warning_messages = [
        record.getMessage()
        for record in caplog.records
        if record.levelno == logging.WARNING and record.name == "app.services.upload_storage"
    ]
    assert any(
        "document-1/contract.docx" in message and "RuntimeError" in message
        for message in warning_messages
    ), f"Expected warning with path and error type, got: {warning_messages}"


def test_delete_stored_upload_logs_warning_when_local_unlink_fails(monkeypatch, tmp_path, caplog):
    monkeypatch.setattr(settings, "upload_storage_backend", "local", raising=False)
    monkeypatch.setattr(settings, "uploads_dir", str(tmp_path), raising=False)
    locked_file = tmp_path / "locked-draft.docx"
    locked_file.write_bytes(b"locked-content")

    original_unlink = Path.unlink

    def failing_unlink(self, *args, **kwargs):
        if self.resolve() == locked_file.resolve():
            raise PermissionError("file in use")
        return original_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", failing_unlink)

    with caplog.at_level(logging.WARNING, logger="app.services.upload_storage"):
        upload_storage.delete_stored_upload("locked-draft.docx")

    warning_messages = [
        record.getMessage()
        for record in caplog.records
        if record.levelno == logging.WARNING and record.name == "app.services.upload_storage"
    ]
    assert any(
        "locked-draft.docx" in message and "PermissionError" in message
        for message in warning_messages
    ), f"Expected warning with path and error type, got: {warning_messages}"


def test_delete_stored_upload_handles_leading_slash_in_object_storage_without_raising(monkeypatch, caplog):
    fake_client = _enable_fake_object_storage(monkeypatch)
    fake_client.objects[("redline-test", "doc-1/legacy.docx")] = (b"bytes", None)

    with caplog.at_level(logging.WARNING, logger="app.services.upload_storage"):
        upload_storage.delete_stored_upload("/doc-1/legacy.docx")

    assert fake_client.deleted == [("redline-test", "doc-1/legacy.docx")]
