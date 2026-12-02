from __future__ import annotations

import json
import logging
from uuid import uuid4

from ocr_service.logging_utils import JsonFormatter


def test_json_formatter_serializes_job_context_without_arbitrary_record_fields() -> None:
    job_id = uuid4()
    record = logging.LogRecord(
        name="ocr.api",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="OCR job created",
        args=(),
        exc_info=None,
    )
    record.job_id = job_id
    record.document_id = "document-1"
    record.authorization = "Bearer must-not-be-logged"

    payload = json.loads(JsonFormatter().format(record))

    assert payload["job_id"] == str(job_id)
    assert payload["document_id"] == "document-1"
    assert "authorization" not in payload
    assert "must-not-be-logged" not in json.dumps(payload)
