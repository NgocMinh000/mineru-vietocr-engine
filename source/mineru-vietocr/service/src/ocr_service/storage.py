from __future__ import annotations

import hashlib
import json
import mimetypes
from dataclasses import dataclass
from contextlib import closing
from pathlib import Path
from typing import Any, BinaryIO

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from .errors import (
    RetryableServiceError,
    SourceChangedError,
    SourceForbiddenError,
    SourceNotFoundError,
    SourceTooLargeError,
)
from .settings import Settings


def normalize_etag(value: str | None) -> str | None:
    return value.strip('"') if value else None


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


@dataclass(frozen=True)
class SourceMetadata:
    bucket: str
    object_key: str
    version_id: str | None
    etag: str
    size: int
    content_type: str | None

    def as_request_source(self) -> dict[str, Any]:
        return {
            "bucket": self.bucket,
            "object_key": self.object_key,
            "version_id": self.version_id,
            "etag": self.etag,
            "size": self.size,
            "content_type": self.content_type,
        }


class ObjectStorage:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.client = boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint_url,
            aws_access_key_id=settings.s3_access_key,
            aws_secret_access_key=settings.s3_secret_key,
            region_name=settings.s3_region,
            use_ssl=settings.s3_use_ssl,
            config=Config(
                signature_version="s3v4",
                s3={"addressing_style": "path"},
                retries={"max_attempts": 4, "mode": "standard"},
                connect_timeout=settings.s3_connect_timeout_seconds,
                read_timeout=settings.s3_read_timeout_seconds,
            ),
        )

    def _assert_allowed(self, bucket: str, object_key: str) -> None:
        if not any(
            bucket == allowed_bucket and object_key.startswith(prefix)
            for allowed_bucket, prefix in self.settings.allowed_source_prefixes
        ):
            raise SourceForbiddenError("source bucket/object prefix is not allowed")

    def head_source(
        self,
        *,
        bucket: str,
        object_key: str,
        version_id: str | None = None,
        expected_etag: str | None = None,
    ) -> SourceMetadata:
        self._assert_allowed(bucket, object_key)
        kwargs: dict[str, Any] = {"Bucket": bucket, "Key": object_key}
        if version_id:
            kwargs["VersionId"] = version_id
        try:
            response = self.client.head_object(**kwargs)
        except ClientError as exc:
            error_code = str(exc.response.get("Error", {}).get("Code", ""))
            if error_code in {"404", "NoSuchKey", "NoSuchObject", "NotFound"}:
                raise SourceNotFoundError("source object does not exist") from exc
            if error_code in {"403", "AccessDenied", "InvalidAccessKeyId"}:
                raise SourceForbiddenError("source object cannot be accessed") from exc
            raise RetryableServiceError(f"failed to inspect source object: {exc}") from exc
        except BotoCoreError as exc:
            raise RetryableServiceError(f"failed to inspect source object: {exc}") from exc
        size = int(response["ContentLength"])
        if size > self.settings.max_source_bytes:
            raise SourceTooLargeError(
                f"source is {size} bytes; limit is {self.settings.max_source_bytes}"
            )
        actual_etag = normalize_etag(response.get("ETag")) or ""
        if not actual_etag:
            raise RetryableServiceError(
                "source object metadata did not include a usable ETag"
            )
        if expected_etag and normalize_etag(expected_etag) != actual_etag:
            raise SourceChangedError("source ETag does not match the submitted ETag")
        return SourceMetadata(
            bucket=bucket,
            object_key=object_key,
            version_id=response.get("VersionId") or version_id,
            etag=actual_etag,
            size=size,
            content_type=response.get("ContentType"),
        )

    def download_source(self, job: dict[str, Any], destination: Path) -> None:
        metadata = self.head_source(
            bucket=job["source_bucket"],
            object_key=job["source_object_key"],
            version_id=job.get("source_version_id"),
            expected_etag=job["source_etag"],
        )
        if metadata.size != job["source_size_bytes"]:
            raise SourceChangedError("source size changed after job submission")

        kwargs: dict[str, Any] = {
            "Bucket": metadata.bucket,
            "Key": metadata.object_key,
        }
        if metadata.version_id:
            kwargs["VersionId"] = metadata.version_id
        else:
            kwargs["IfMatch"] = metadata.etag
        try:
            response = self.client.get_object(**kwargs)
            destination.parent.mkdir(parents=True, exist_ok=True)
            with closing(response["Body"]), destination.open("wb") as handle:
                downloaded = self._copy_limited(response["Body"], handle)
            if downloaded != metadata.size:
                raise RetryableServiceError(
                    f"source download was incomplete: expected {metadata.size} bytes, "
                    f"received {downloaded}"
                )
        except SourceTooLargeError:
            raise
        except ClientError as exc:
            error_code = str(exc.response.get("Error", {}).get("Code", ""))
            if error_code in {"412", "PreconditionFailed"}:
                raise SourceChangedError(
                    "source changed between validation and download"
                ) from exc
            raise RetryableServiceError(f"failed to download source object: {exc}") from exc
        except (BotoCoreError, OSError) as exc:
            raise RetryableServiceError(f"failed to download source object: {exc}") from exc

    def _copy_limited(self, source: BinaryIO, destination: BinaryIO) -> int:
        total = 0
        while True:
            chunk = source.read(1024 * 1024)
            if not chunk:
                break
            total += len(chunk)
            if total > self.settings.max_source_bytes:
                raise SourceTooLargeError("source exceeded byte limit while downloading")
            destination.write(chunk)
        return total

    def ensure_bucket(self, bucket: str) -> None:
        try:
            self.client.head_bucket(Bucket=bucket)
        except ClientError as exc:
            error_code = str(exc.response.get("Error", {}).get("Code", ""))
            if error_code not in {"404", "NoSuchBucket", "NotFound"}:
                raise
            self.client.create_bucket(Bucket=bucket)

    def enable_bucket_versioning(self, bucket: str) -> None:
        self.client.put_bucket_versioning(
            Bucket=bucket,
            VersioningConfiguration={"Status": "Enabled"},
        )

    def configure_debug_lifecycle(self) -> None:
        self.client.put_bucket_lifecycle_configuration(
            Bucket=self.settings.debug_bucket,
            LifecycleConfiguration={
                "Rules": [
                    {
                        "ID": "expire-debug-artifacts",
                        "Status": "Enabled",
                        "Filter": {"Prefix": ""},
                        "Expiration": {"Days": self.settings.debug_retention_days},
                        "AbortIncompleteMultipartUpload": {"DaysAfterInitiation": 1},
                    }
                ]
            },
        )

    def upload_file(self, bucket: str, object_key: str, path: Path) -> dict[str, Any]:
        content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        try:
            self.client.upload_file(
                str(path),
                bucket,
                object_key,
                ExtraArgs={"ContentType": content_type},
            )
        except (BotoCoreError, ClientError, OSError) as exc:
            raise RetryableServiceError(f"failed to upload artifact: {exc}") from exc
        return {
            "bucket": bucket,
            "object_key": object_key,
            "size": path.stat().st_size,
            "sha256": sha256_file(path),
            "content_type": content_type,
        }

    def upload_json(self, bucket: str, object_key: str, value: dict[str, Any]) -> dict[str, Any]:
        payload = json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2).encode(
            "utf-8"
        )
        try:
            self.client.put_object(
                Bucket=bucket,
                Key=object_key,
                Body=payload,
                ContentType="application/json; charset=utf-8",
            )
        except (BotoCoreError, ClientError) as exc:
            raise RetryableServiceError(f"failed to upload manifest: {exc}") from exc
        return {
            "bucket": bucket,
            "object_key": object_key,
            "size": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest(),
            "content_type": "application/json; charset=utf-8",
        }

    def delete_prefix(self, bucket: str, prefix: str) -> None:
        """Delete only the exact, caller-scoped job prefix in bounded batches."""
        if not prefix or not prefix.endswith("/"):
            raise ValueError("delete prefix must be non-empty and end with a slash")
        continuation_token: str | None = None
        try:
            while True:
                request: dict[str, Any] = {
                    "Bucket": bucket,
                    "Prefix": prefix,
                    "MaxKeys": 1000,
                }
                if continuation_token:
                    request["ContinuationToken"] = continuation_token
                response = self.client.list_objects_v2(**request)
                objects = [{"Key": item["Key"]} for item in response.get("Contents", [])]
                if objects:
                    self.client.delete_objects(
                        Bucket=bucket,
                        Delete={"Objects": objects, "Quiet": True},
                    )
                if not response.get("IsTruncated"):
                    break
                continuation_token = response.get("NextContinuationToken")
                if not continuation_token:
                    raise RetryableServiceError(
                        "object listing was truncated without a continuation token"
                    )
        except (BotoCoreError, ClientError) as exc:
            raise RetryableServiceError(f"failed to clean artifact prefix: {exc}") from exc

    def ping(self) -> bool:
        # A scoped service identity need not have the global ListAllMyBuckets grant.
        self.client.head_bucket(Bucket=self.settings.results_bucket)
        return True
