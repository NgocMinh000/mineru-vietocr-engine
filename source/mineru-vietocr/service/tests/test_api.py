from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest

from ocr_service.api import app, cache, database, get_settings, storage
from ocr_service.contracts import CreateJobRequest
from ocr_service.database import IdempotencyConflictError
from ocr_service.settings import Settings
from ocr_service.storage import SourceMetadata


TOKEN = "0123456789abcdef0123456789abcdef"


class FakeDatabase:
    def __init__(self) -> None:
        self.conflict = False
        self.existing: dict[str, Any] | None = None
        now = datetime.now(timezone.utc)
        self.row = {
            "id": uuid4(),
            "document_id": "doc-1",
            "status": "queued",
            "parse_method": "auto",
            "detected_format": None,
            "processor": None,
            "attempt_count": 0,
            "max_attempts": 4,
            "result_manifest_key": None,
            "error_code": None,
            "error_message": None,
            "created_at": now,
            "updated_at": now,
            "started_at": None,
            "completed_at": None,
        }

    async def create_job(
        self, **_kwargs: Any
    ) -> tuple[dict[str, Any], bool]:
        if self.conflict:
            raise IdempotencyConflictError("different request")
        return self.row, False

    async def get_job(self, _job_id: UUID) -> dict[str, Any]:
        return self.row

    async def get_job_by_idempotency_key(
        self, _idempotency_key: str
    ) -> dict[str, Any] | None:
        return self.existing

    async def cancel_job(self, _job_id: UUID) -> dict[str, Any]:
        self.row["status"] = "canceled"
        return self.row


class FakeStorage:
    def head_source(self, **_kwargs: Any) -> SourceMetadata:
        return SourceMetadata(
            bucket="documents",
            object_key="incoming/a.pdf",
            version_id="v1",
            etag="etag",
            size=100,
            content_type="application/pdf",
        )


class FakeCache:
    async def safe_set_job(self, _job: dict[str, Any]) -> None:
        return None

    async def safe_get_job(self, _job_id: UUID) -> None:
        return None


@pytest.fixture
def api_dependencies() -> Iterator[FakeDatabase]:
    fake_db = FakeDatabase()
    settings = Settings(internal_token=TOKEN, _env_file=None)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[database] = lambda: fake_db
    app.dependency_overrides[storage] = FakeStorage
    app.dependency_overrides[cache] = FakeCache
    yield fake_db
    app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_create_job_requires_service_token_and_idempotency(
    api_dependencies: FakeDatabase,
) -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        payload = {
            "document_id": "doc-1",
            "source": {"bucket": "documents", "object_key": "incoming/a.pdf"},
        }
        unauthorized = await client.post("/v1/ocr/jobs", json=payload)
        assert unauthorized.status_code == 401

        missing_key = await client.post(
            "/v1/ocr/jobs",
            json=payload,
            headers={"Authorization": f"Bearer {TOKEN}"},
        )
        assert missing_key.status_code == 400

        created = await client.post(
            "/v1/ocr/jobs",
            json=payload,
            headers={
                "Authorization": f"Bearer {TOKEN}",
                "Idempotency-Key": "doc-1-v1",
            },
        )
        assert created.status_code == 202
        assert created.json()["job"]["status"] == "queued"


@pytest.mark.asyncio
async def test_idempotency_conflict_maps_to_http_409(
    api_dependencies: FakeDatabase,
) -> None:
    api_dependencies.conflict = True
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post(
            "/v1/ocr/jobs",
            json={
                "document_id": "doc-1",
                "source": {
                    "bucket": "documents",
                    "object_key": "incoming/a.pdf",
                },
            },
            headers={
                "Authorization": f"Bearer {TOKEN}",
                "Idempotency-Key": "doc-1-v1",
            },
        )
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "IDEMPOTENCY_CONFLICT"


@pytest.mark.asyncio
async def test_blank_idempotency_key_is_rejected(
    api_dependencies: FakeDatabase,
) -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post(
            "/v1/ocr/jobs",
            json={
                "document_id": "doc-1",
                "source": {
                    "bucket": "documents",
                    "object_key": "incoming/a.pdf",
                },
            },
            headers={
                "Authorization": f"Bearer {TOKEN}",
                "Idempotency-Key": "        ",
            },
        )
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "INVALID_IDEMPOTENCY_KEY"


@pytest.mark.asyncio
async def test_request_body_limit_and_security_headers(
    api_dependencies: FakeDatabase,
) -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post(
            "/v1/ocr/jobs",
            content=b"x" * 65_537,
            headers={"Authorization": f"Bearer {TOKEN}"},
        )
    assert response.status_code == 413
    assert response.json()["detail"]["code"] == "REQUEST_BODY_TOO_LARGE"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.asyncio
async def test_untrusted_host_is_rejected(api_dependencies: FakeDatabase) -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://evil.example") as client:
        response = await client.get(
            f"/v1/ocr/jobs/{api_dependencies.row['id']}",
            headers={"Authorization": f"Bearer {TOKEN}"},
        )
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_completed_result_returns_manifest_reference(
    api_dependencies: FakeDatabase,
) -> None:
    api_dependencies.row.update(
        {
            "status": "completed",
            "result_manifest_key": "doc/job/manifest.json",
            "result_summary": {
                "manifest": {
                    "bucket": "ocr-results",
                    "object_key": "doc/job/manifest.json",
                    "size": 100,
                    "sha256": "a" * 64,
                    "content_type": "application/json; charset=utf-8",
                },
                "processor": "mineru_pipeline",
                "detected_format": "pdf",
                "metrics": {"page_count": 1},
                "artifacts": {
                    "document.md": {
                        "bucket": "ocr-results",
                        "object_key": "doc/job/document.md",
                        "size": 42,
                        "sha256": "b" * 64,
                        "content_type": "text/markdown",
                    }
                },
            },
        }
    )
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get(
            f"/v1/ocr/jobs/{api_dependencies.row['id']}/result",
            headers={"Authorization": f"Bearer {TOKEN}"},
        )
    assert response.status_code == 200
    assert response.json()["manifest_object_key"] == "doc/job/manifest.json"
    assert response.json()["artifacts"]["document.md"]["object_key"].endswith(
        "document.md"
    )


@pytest.mark.asyncio
async def test_idempotent_reuse_does_not_revalidate_changed_source(
    api_dependencies: FakeDatabase,
) -> None:
    payload = CreateJobRequest.model_validate(
        {
            "document_id": "doc-1",
            "source": {"bucket": "documents", "object_key": "incoming/a.pdf"},
        }
    )
    api_dependencies.row["request_hash"] = payload.request_hash()
    api_dependencies.existing = api_dependencies.row

    class MustNotReadStorage:
        def head_source(self, **_kwargs: Any) -> None:
            raise AssertionError("idempotent reuse must not HEAD source again")

    app.dependency_overrides[storage] = MustNotReadStorage
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post(
            "/v1/ocr/jobs",
            json=payload.model_dump(mode="json"),
            headers={
                "Authorization": f"Bearer {TOKEN}",
                "Idempotency-Key": "doc-1-v1",
            },
        )
    assert response.status_code == 202
    assert response.json()["reused"] is True


@pytest.mark.asyncio
async def test_unsupported_extension_is_rejected_before_minio(
    api_dependencies: FakeDatabase,
) -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post(
            "/v1/ocr/jobs",
            json={
                "document_id": "doc-legacy",
                "source": {
                    "bucket": "documents",
                    "object_key": "incoming/legacy.doc",
                },
            },
            headers={
                "Authorization": f"Bearer {TOKEN}",
                "Idempotency-Key": "doc-legacy-v1",
            },
        )
    assert response.status_code == 415
    assert response.json()["detail"]["code"] == "UNSUPPORTED_FORMAT"
