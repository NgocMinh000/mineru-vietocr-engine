from __future__ import annotations

import asyncio
import os
import time
from pathlib import Path
from uuid import uuid4

import asyncpg
import boto3
import httpx
import pytest


pytestmark = pytest.mark.integration


def required_environment(name: str) -> str:
    value = os.getenv(name)
    if not value:
        pytest.skip(f"{name} is required for Compose integration tests")
    return value


def test_document_job_completes_and_publishes_terminal_outbox() -> None:
    if os.getenv("RUN_OCR_COMPOSE_INTEGRATION") != "1":
        pytest.skip("set RUN_OCR_COMPOSE_INTEGRATION=1 to run the GPU stack test")

    token = required_environment("OCR_INTERNAL_TOKEN")
    minio_user = required_environment("MINIO_ROOT_USER")
    minio_password = required_environment("MINIO_ROOT_PASSWORD")
    database_url = required_environment("OCR_TEST_DATABASE_URL")
    api_url = os.getenv("OCR_TEST_API_URL", "http://127.0.0.1:8080")
    s3_url = os.getenv("OCR_TEST_S3_URL", "http://127.0.0.1:9000")
    repository = Path(__file__).resolve().parents[3]
    fixture = repository / "examples/mineru_vi_test.png"
    expected = (repository / "examples/expected/mineru_vi_test.md").read_text(
        encoding="utf-8"
    ).strip()
    unique = str(uuid4())
    object_key = f"incoming/integration/{unique}.png"

    s3 = boto3.client(
        "s3",
        endpoint_url=s3_url,
        aws_access_key_id=minio_user,
        aws_secret_access_key=minio_password,
    )
    s3.upload_file(str(fixture), "documents", object_key)

    headers = {
        "Authorization": f"Bearer {token}",
        "Idempotency-Key": f"compose-smoke-{unique}",
    }
    with httpx.Client(timeout=30) as client:
        created = client.post(
            f"{api_url}/v1/ocr/jobs",
            headers=headers,
            json={
                "document_id": f"compose-smoke-{unique}",
                "source": {"bucket": "documents", "object_key": object_key},
                "parse_method": "ocr",
            },
        )
        created.raise_for_status()
        job_id = created.json()["job"]["id"]
        deadline = time.monotonic() + 900
        while time.monotonic() < deadline:
            status = client.get(
                f"{api_url}/v1/ocr/jobs/{job_id}", headers=headers
            )
            status.raise_for_status()
            state = status.json()["status"]
            if state == "completed":
                break
            if state in {"failed", "canceled"}:
                pytest.fail(f"OCR job ended in {state}: {status.text}")
            time.sleep(2)
        else:
            pytest.fail("OCR job did not complete within 15 minutes")

        result = client.get(
            f"{api_url}/v1/ocr/jobs/{job_id}/result", headers=headers
        )
        result.raise_for_status()
    result_body = result.json()
    manifest_key = result_body["manifest_object_key"]
    manifest = s3.get_object(Bucket="ocr-results", Key=manifest_key)["Body"].read()
    assert b'"vietocr_config_sha256"' in manifest
    markdown_key = result_body["artifacts"]["document.md"]["object_key"]
    markdown = (
        s3.get_object(Bucket="ocr-results", Key=markdown_key)["Body"]
        .read()
        .decode("utf-8")
        .strip()
    )
    assert markdown == expected

    async def terminal_event_was_published() -> bool:
        connection = await asyncpg.connect(database_url)
        try:
            for _ in range(30):
                found = await connection.fetchval(
                    """
                    SELECT EXISTS (
                        SELECT 1 FROM outbox_events
                        WHERE aggregate_id = $1::uuid
                          AND event_type = 'ocr.job.completed.v1'
                          AND published_at IS NOT NULL
                    )
                    """,
                    job_id,
                )
                if found:
                    return True
                await asyncio.sleep(1)
            return False
        finally:
            await connection.close()

    assert asyncio.run(terminal_event_was_published())
