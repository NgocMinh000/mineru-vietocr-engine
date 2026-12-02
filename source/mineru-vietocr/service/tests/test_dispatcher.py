from __future__ import annotations

import pytest

from ocr_service.dispatcher import decode_payload


def test_outbox_payload_accepts_decoded_json_or_asyncpg_string() -> None:
    expected = {"schema_version": 1, "job_id": "abc"}
    assert decode_payload(expected) == expected
    assert decode_payload('{"schema_version": 1, "job_id": "abc"}') == expected


def test_outbox_payload_rejects_non_object_json() -> None:
    with pytest.raises(TypeError):
        decode_payload("[]")
