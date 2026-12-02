from __future__ import annotations

from contextlib import AbstractAsyncContextManager
from typing import Any
from uuid import uuid4

import pytest

from ocr_service.database import Database
from ocr_service.settings import Settings


class AsyncContext(AbstractAsyncContextManager[Any]):
    def __init__(self, value: Any) -> None:
        self.value = value

    async def __aenter__(self) -> Any:
        return self.value

    async def __aexit__(self, *_args: Any) -> None:
        return None


class RenewedLeaseConnection:
    def __init__(self, job_id: Any, worker_id: str) -> None:
        self.job_id = job_id
        self.worker_id = worker_id
        self.fetch_count = 0

    def transaction(self) -> AsyncContext:
        return AsyncContext(self)

    async def fetchrow(self, _query: str, selected_job_id: Any) -> dict[str, Any]:
        self.fetch_count += 1
        assert selected_job_id == self.job_id
        return {
            "id": self.job_id,
            "lease_owner": self.worker_id,
            "lease_is_expired": False,
            "status": "processing",
        }


class FakePool:
    def __init__(self, connection: RenewedLeaseConnection) -> None:
        self.connection = connection

    def acquire(self) -> AsyncContext:
        return AsyncContext(self.connection)


class CancelConnection:
    def __init__(self, job_id: Any) -> None:
        self.job_id = job_id
        self.event_payload: dict[str, Any] | None = None

    def transaction(self) -> AsyncContext:
        return AsyncContext(self)

    async def fetchrow(self, query: str, selected_job_id: Any) -> dict[str, Any]:
        assert selected_job_id == self.job_id
        assert "error_code = NULL" in query
        assert "error_message = NULL" in query
        return {
            "id": self.job_id,
            "document_id": "document-1",
            "status": "canceled",
            "result_manifest_key": None,
            "error_code": None,
        }

    async def execute(self, _query: str, *_args: Any) -> str:
        self.event_payload = _args[-1]
        return "INSERT 0 1"


@pytest.mark.asyncio
async def test_lease_recovery_rechecks_expiry_under_row_lock() -> None:
    job_id = uuid4()
    worker_id = "worker-1"
    connection = RenewedLeaseConnection(job_id, worker_id)
    database = Database(Settings(_env_file=None))
    database.pool = FakePool(connection)  # type: ignore[assignment]

    with pytest.raises(RuntimeError, match="no longer expired"):
        await database.fail_or_retry(
            job_id,
            worker_id,
            error_code="WORKER_LEASE_EXPIRED",
            error_message="expired",
            retryable=True,
            require_expired_lease=True,
        )

    assert connection.fetch_count == 1


@pytest.mark.asyncio
async def test_cancel_clears_previous_attempt_error_from_terminal_event() -> None:
    job_id = uuid4()
    connection = CancelConnection(job_id)
    database = Database(Settings(_env_file=None))
    database.pool = FakePool(connection)  # type: ignore[assignment]

    row = await database.cancel_job(job_id)

    assert row is not None
    assert row["error_code"] is None
    assert connection.event_payload is not None
    assert connection.event_payload["event_type"] == "ocr.job.canceled.v1"
    assert connection.event_payload["error_code"] is None
