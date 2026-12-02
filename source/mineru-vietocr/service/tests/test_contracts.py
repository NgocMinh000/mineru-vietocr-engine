from __future__ import annotations

from uuid import uuid4

import pytest
from pydantic import ValidationError

from ocr_service.contracts import (
    CommandMessage,
    CreateJobRequest,
    EventEnvelope,
    JobStatus,
    SourceReference,
)


def test_request_hash_is_stable_and_sensitive_to_parse_method() -> None:
    first = CreateJobRequest(
        document_id="doc-1",
        source=SourceReference(bucket="documents", object_key="incoming/a.pdf"),
    )
    same = CreateJobRequest.model_validate(first.model_dump())
    forced = CreateJobRequest(
        document_id="doc-1",
        source=first.source,
        parse_method="ocr",
    )
    assert first.request_hash() == same.request_hash()
    assert first.request_hash() != forced.request_hash()
    assert first.source_extension == ".pdf"


def test_source_key_and_extra_fields_are_rejected() -> None:
    with pytest.raises(ValidationError):
        SourceReference(bucket="documents", object_key="/incoming/a.pdf")
    with pytest.raises(ValidationError):
        SourceReference.model_validate(
            {"bucket": "documents", "object_key": "a.pdf", "url": "https://bad"}
        )


@pytest.mark.parametrize(
    ("bucket", "object_key"),
    [
        ("Documents", "incoming/a.pdf"),
        ("127.0.0.1", "incoming/a.pdf"),
        ("documents", "incoming/a.pdf\nspoofed"),
    ],
)
def test_source_reference_rejects_ambiguous_names(
    bucket: str, object_key: str
) -> None:
    with pytest.raises(ValidationError):
        SourceReference(bucket=bucket, object_key=object_key)


def test_document_id_rejects_control_characters() -> None:
    with pytest.raises(ValidationError):
        CreateJobRequest(
            document_id="doc\nspoofed",
            source=SourceReference(
                bucket="documents", object_key="incoming/a.pdf"
            ),
        )


def test_command_contract_is_strict() -> None:
    command = CommandMessage(
        event_id=uuid4(),
        job_id=uuid4(),
    )
    assert command.command == "process_ocr"
    with pytest.raises(ValidationError):
        CommandMessage.model_validate(
            {
                **command.model_dump(mode="json"),
                "schema_version": 2,
            }
        )


def test_terminal_event_contract_rejects_mismatched_shape() -> None:
    event = {
        "event_id": str(uuid4()),
        "event_type": "ocr.job.completed.v1",
        "occurred_at": "2026-09-14T00:00:00Z",
        "job_id": str(uuid4()),
        "document_id": "doc-1",
        "status": JobStatus.COMPLETED,
        "result_manifest_key": "doc/job/manifest.json",
    }
    assert EventEnvelope.model_validate(event).status == JobStatus.COMPLETED
    with pytest.raises(ValidationError, match="event_type and status"):
        EventEnvelope.model_validate({**event, "status": JobStatus.FAILED})
    with pytest.raises(ValidationError, match="result manifest"):
        EventEnvelope.model_validate({**event, "result_manifest_key": None})
