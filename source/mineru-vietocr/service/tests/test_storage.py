from __future__ import annotations

import io
from typing import Any

import pytest
from botocore.exceptions import ClientError

from ocr_service.errors import (
    RetryableServiceError,
    SourceForbiddenError,
    SourceTooLargeError,
)
from ocr_service.settings import Settings
from ocr_service.storage import ObjectStorage


def settings(**overrides: Any) -> Settings:
    return Settings(
        internal_token="0123456789abcdef0123456789abcdef",
        s3_access_key="test",
        s3_secret_key="test",
        _env_file=None,
        **overrides,
    )


def test_source_allowlist_rejects_untrusted_prefix() -> None:
    storage = ObjectStorage(settings(source_allowlist="documents:incoming/"))
    with pytest.raises(SourceForbiddenError):
        storage._assert_allowed("documents", "private/document.pdf")


def test_stream_copy_enforces_limit_and_reports_exact_size() -> None:
    storage = ObjectStorage(settings(max_source_bytes=4))
    destination = io.BytesIO()
    assert storage._copy_limited(io.BytesIO(b"1234"), destination) == 4
    with pytest.raises(SourceTooLargeError):
        storage._copy_limited(io.BytesIO(b"12345"), io.BytesIO())


def test_delete_prefix_never_accepts_bucket_wide_or_ambiguous_target() -> None:
    storage = ObjectStorage(settings())
    with pytest.raises(ValueError):
        storage.delete_prefix("ocr-results", "")
    with pytest.raises(ValueError):
        storage.delete_prefix("ocr-results", "document/job")


def test_source_without_etag_is_rejected_as_invalid_storage_metadata() -> None:
    storage = ObjectStorage(settings())

    class MissingEtagClient:
        def head_object(self, **_kwargs: Any) -> dict[str, Any]:
            return {"ContentLength": 12, "ContentType": "application/pdf"}

    storage.client = MissingEtagClient()  # type: ignore[assignment]
    with pytest.raises(RetryableServiceError, match="ETag"):
        storage.head_source(bucket="documents", object_key="incoming/a.pdf")


def test_ensure_bucket_only_creates_when_bucket_is_missing() -> None:
    storage = ObjectStorage(settings())

    class MissingBucketClient:
        created: list[str] = []

        def head_bucket(self, **_kwargs: Any) -> None:
            raise ClientError(
                {"Error": {"Code": "NoSuchBucket", "Message": "missing"}},
                "HeadBucket",
            )

        def create_bucket(self, *, Bucket: str) -> None:
            self.created.append(Bucket)

    client = MissingBucketClient()
    storage.client = client  # type: ignore[assignment]
    storage.ensure_bucket("ocr-debug")
    assert client.created == ["ocr-debug"]


def test_ensure_bucket_does_not_mask_access_denied() -> None:
    storage = ObjectStorage(settings())

    class ForbiddenBucketClient:
        def head_bucket(self, **_kwargs: Any) -> None:
            raise ClientError(
                {"Error": {"Code": "AccessDenied", "Message": "forbidden"}},
                "HeadBucket",
            )

    storage.client = ForbiddenBucketClient()  # type: ignore[assignment]
    with pytest.raises(ClientError):
        storage.ensure_bucket("ocr-debug")
