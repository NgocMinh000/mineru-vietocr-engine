from __future__ import annotations

import hashlib
import ipaddress
import json
import re
import unicodedata
from datetime import datetime
from enum import StrEnum
from pathlib import PurePosixPath
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


def _has_control_characters(value: str) -> bool:
    return any(unicodedata.category(character).startswith("C") for character in value)


class JobStatus(StrEnum):
    QUEUED = "queued"
    PROCESSING = "processing"
    STORING = "storing"
    COMPLETED = "completed"
    RETRYING = "retrying"
    FAILED = "failed"
    CANCELED = "canceled"


TERMINAL_STATUSES = {
    JobStatus.COMPLETED,
    JobStatus.FAILED,
    JobStatus.CANCELED,
}

SUPPORTED_SOURCE_EXTENSIONS = {
    ".pdf",
    ".png",
    ".jpeg",
    ".jpg",
    ".jp2",
    ".webp",
    ".gif",
    ".bmp",
    ".tif",
    ".tiff",
    ".docx",
    ".pptx",
    ".xlsx",
    ".txt",
}


class SourceReference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bucket: str = Field(min_length=3, max_length=63)
    object_key: str = Field(min_length=1, max_length=1024)
    version_id: str | None = Field(default=None, max_length=1024)
    etag: str | None = Field(default=None, max_length=128)

    @field_validator("bucket")
    @classmethod
    def safe_bucket(cls, value: str) -> str:
        if not re.fullmatch(r"[a-z0-9][a-z0-9.-]*[a-z0-9]", value):
            raise ValueError("invalid S3 bucket name")
        if ".." in value or ".-" in value or "-." in value:
            raise ValueError("invalid S3 bucket name")
        try:
            ipaddress.ip_address(value)
        except ValueError:
            return value
        raise ValueError("S3 bucket name must not be an IP address")

    @field_validator("object_key")
    @classmethod
    def safe_object_key(cls, value: str) -> str:
        if value.startswith("/") or _has_control_characters(value):
            raise ValueError("invalid object key")
        return value

    @field_validator("version_id", "etag")
    @classmethod
    def safe_optional_metadata(cls, value: str | None) -> str | None:
        if value is not None and _has_control_characters(value):
            raise ValueError("metadata must not contain control characters")
        return value


class CreateJobRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: str = Field(min_length=1, max_length=200)
    source: SourceReference
    parse_method: Literal["auto", "ocr"] = "auto"

    @field_validator("document_id")
    @classmethod
    def safe_document_id(cls, value: str) -> str:
        if not value.strip() or _has_control_characters(value):
            raise ValueError("document_id must not be blank or contain control characters")
        return value

    def request_hash(self) -> str:
        canonical = {
            "document_id": self.document_id,
            "source": self.source.model_dump(mode="json"),
            "parse_method": self.parse_method,
        }
        payload = json.dumps(
            canonical, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()

    @property
    def source_extension(self) -> str:
        return PurePosixPath(self.source.object_key).suffix.lower()


class CommandMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = 1
    event_id: UUID
    job_id: UUID
    command: Literal["process_ocr"] = "process_ocr"


class JobView(BaseModel):
    id: UUID
    document_id: str
    status: JobStatus
    parse_method: Literal["auto", "ocr"]
    detected_format: str | None = None
    processor: Literal["mineru_pipeline", "office_native", "text_passthrough"] | None = None
    attempt_count: int
    max_attempts: int
    result_manifest_key: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None


class CreateJobResponse(BaseModel):
    job: JobView
    reused: bool
    status_url: str
    result_url: str


class ArtifactMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bucket: str
    object_key: str
    size: int = Field(ge=0)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    content_type: str


class ResultView(BaseModel):
    job_id: UUID
    document_id: str
    status: Literal[JobStatus.COMPLETED]
    manifest_bucket: str
    manifest_object_key: str
    manifest: ArtifactMetadata
    processor: Literal["mineru_pipeline", "office_native", "text_passthrough"]
    detected_format: str
    metrics: dict[str, Any]
    artifacts: dict[str, ArtifactMetadata]


class ErrorPayload(BaseModel):
    code: str
    message: str


class EventEnvelope(BaseModel):
    schema_version: Literal[1] = 1
    event_id: UUID
    event_type: Literal[
        "ocr.job.completed.v1",
        "ocr.job.failed.v1",
        "ocr.job.canceled.v1",
    ]
    occurred_at: datetime
    job_id: UUID
    document_id: str
    status: JobStatus
    result_manifest_key: str | None = None
    error_code: str | None = None

    @model_validator(mode="after")
    def terminal_shape_is_consistent(self) -> "EventEnvelope":
        expected_type = f"ocr.job.{self.status.value}.v1"
        if self.event_type != expected_type:
            raise ValueError("event_type and status do not match")
        if self.status == JobStatus.COMPLETED:
            if not self.result_manifest_key or self.error_code is not None:
                raise ValueError("completed event requires only a result manifest")
        elif self.status == JobStatus.FAILED:
            if not self.error_code or self.result_manifest_key is not None:
                raise ValueError("failed event requires only an error code")
        elif self.status == JobStatus.CANCELED:
            if self.result_manifest_key is not None or self.error_code is not None:
                raise ValueError("canceled event must not include result/error fields")
        else:
            raise ValueError("only terminal statuses can be published as events")
        return self
