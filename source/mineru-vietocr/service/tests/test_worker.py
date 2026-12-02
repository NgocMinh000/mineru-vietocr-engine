from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest

import ocr_service.worker as worker_module
from ocr_service.errors import CorruptSourceError, GpuOutOfMemoryError
from ocr_service.processing import PreparedBundle
from ocr_service.settings import Settings
from ocr_service.worker import Worker, classify_exception, configure_mineru_environment


class FakeMessage:
    def __init__(self, body: bytes) -> None:
        self.body = body
        self.acked = False
        self.rejected = False
        self.requeue: bool | None = None

    async def ack(self) -> None:
        self.acked = True

    async def reject(self, *, requeue: bool) -> None:
        self.rejected = True
        self.requeue = requeue


class FakeDatabase:
    def __init__(self, status: str = "queued") -> None:
        self.events: list[str] = []
        self.job_id = uuid4()
        self.job = {
            "id": self.job_id,
            "document_id": "doc-1",
            "status": status,
            "attempt_count": 0,
            "max_attempts": 4,
            "updated_at": datetime.now(timezone.utc),
        }

    async def get_job(self, _job_id: UUID) -> dict[str, Any]:
        return self.job

    async def claim_job(self, _job_id: UUID, _worker_id: str) -> dict[str, Any] | None:
        if self.job["status"] not in {"queued", "retrying"}:
            return None
        self.job["status"] = "processing"
        self.job["attempt_count"] += 1
        self.events.append("claimed")
        return self.job

    async def mark_storing(self, *_args: Any, **_kwargs: Any) -> bool:
        self.job["status"] = "storing"
        self.events.append("storing")
        return True

    async def complete_job(self, *_args: Any, **_kwargs: Any) -> dict[str, Any]:
        self.job["status"] = "completed"
        self.events.append("completed")
        return self.job

    async def fail_or_retry(
        self, *_args: Any, retryable: bool, **_kwargs: Any
    ) -> dict[str, Any]:
        self.job["status"] = "retrying" if retryable else "failed"
        self.events.append(self.job["status"])
        return self.job

    async def heartbeat(self, *_args: Any) -> bool:
        return True


class FakeCache:
    async def safe_set_job(self, _job: dict[str, Any]) -> None:
        return None

    async def safe_heartbeat_worker(self, _worker_id: str) -> None:
        return None


class FakeProcessor:
    def __init__(self, root: Path, error: Exception | None = None) -> None:
        self.root = root
        self.error = error
        self.calls = 0
        self.cleaned = False

    def prepare(self, _job: dict[str, Any]) -> PreparedBundle:
        self.calls += 1
        if self.error is not None:
            raise self.error
        self.root.mkdir(parents=True, exist_ok=True)
        return PreparedBundle(
            root=self.root,
            detected_format="pdf",
            processor="mineru_pipeline",
            page_count=1,
            duration_seconds=0.1,
            final_files={},
            debug_files={},
        )

    def upload(
        self, _job: dict[str, Any], _bundle: PreparedBundle
    ) -> dict[str, Any]:
        return {
            "manifest_object_key": "doc/job/manifest.json",
            "metrics": {"artifact_bytes": 10},
        }

    def cleanup_failed_result(self, _job: dict[str, Any]) -> None:
        self.cleaned = True


def settings() -> Settings:
    return Settings(
        internal_token="0123456789abcdef0123456789abcdef",
        heartbeat_seconds=3600,
        lease_seconds=7200,
        _env_file=None,
    )


def command_body(job_id: UUID) -> bytes:
    return json.dumps(
        {
            "schema_version": 1,
            "event_id": str(uuid4()),
            "job_id": str(job_id),
            "command": "process_ocr",
        }
    ).encode()


def test_permanent_service_error_is_not_retried() -> None:
    assert classify_exception(CorruptSourceError("bad")) == (
        "CORRUPT_SOURCE",
        False,
        False,
    )


def test_gpu_oom_requests_retry_and_restart() -> None:
    assert classify_exception(GpuOutOfMemoryError("CUDA out of memory")) == (
        "GPU_OOM",
        True,
        True,
    )


def test_unknown_runtime_failure_is_retryable() -> None:
    assert classify_exception(RuntimeError("network-side failure")) == (
        "WORKER_ERROR",
        True,
        False,
    )


def test_worker_forces_local_offline_model_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    configured = settings()
    for name in (
        "MINERU_TOOLS_CONFIG_JSON",
        "MINERU_MODEL_SOURCE",
        "MINERU_VIETOCR_WEIGHTS",
        "HF_HUB_OFFLINE",
        "TRANSFORMERS_OFFLINE",
    ):
        monkeypatch.delenv(name, raising=False)
    configure_mineru_environment(configured)
    assert os.environ["MINERU_TOOLS_CONFIG_JSON"] == str(configured.mineru_config)
    assert os.environ["MINERU_MODEL_SOURCE"] == "local"
    assert os.environ["MINERU_VIETOCR_WEIGHTS"] == str(configured.vietocr_weights)
    assert os.environ["HF_HUB_OFFLINE"] == "1"
    assert os.environ["TRANSFORMERS_OFFLINE"] == "1"


@pytest.mark.asyncio
async def test_worker_acks_only_after_durable_completion(tmp_path: Path) -> None:
    database = FakeDatabase()
    processor = FakeProcessor(tmp_path / "bundle")
    message = FakeMessage(command_body(database.job_id))
    original_ack = message.ack

    async def ordered_ack() -> None:
        assert database.events[-1] == "completed"
        database.events.append("acked")
        await original_ack()

    message.ack = ordered_ack  # type: ignore[method-assign]
    worker = Worker(
        settings(), database, object(), FakeCache(), processor  # type: ignore[arg-type]
    )
    await worker.handle_message(message)  # type: ignore[arg-type]
    assert message.acked
    assert database.events == ["claimed", "storing", "completed", "acked"]
    assert processor.calls == 1


@pytest.mark.asyncio
async def test_hard_timeout_wraps_inference_and_artifact_upload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = FakeDatabase()
    processor = FakeProcessor(tmp_path / "bundle")
    message = FakeMessage(command_body(database.job_id))
    configured = settings()
    configured.hard_timeout_seconds = 10
    real_wait_for = worker_module.asyncio.wait_for
    observed_timeouts: list[float] = []

    async def recording_wait_for(awaitable: Any, *, timeout: float) -> Any:
        observed_timeouts.append(timeout)
        return await real_wait_for(awaitable, timeout=timeout)

    monkeypatch.setattr(worker_module.asyncio, "wait_for", recording_wait_for)
    worker = Worker(
        configured, database, object(), FakeCache(), processor  # type: ignore[arg-type]
    )
    await worker.handle_message(message)  # type: ignore[arg-type]

    assert message.acked
    assert len(observed_timeouts) == 2
    assert 0 < observed_timeouts[1] <= observed_timeouts[0] == 10


@pytest.mark.asyncio
async def test_terminal_duplicate_is_acked_without_ocr(tmp_path: Path) -> None:
    database = FakeDatabase(status="completed")
    processor = FakeProcessor(tmp_path / "bundle")
    message = FakeMessage(command_body(database.job_id))
    worker = Worker(
        settings(), database, object(), FakeCache(), processor  # type: ignore[arg-type]
    )
    await worker.handle_message(message)  # type: ignore[arg-type]
    assert message.acked
    assert processor.calls == 0


@pytest.mark.asyncio
async def test_invalid_command_is_dead_lettered(tmp_path: Path) -> None:
    database = FakeDatabase()
    processor = FakeProcessor(tmp_path / "bundle")
    message = FakeMessage(b'{"schema_version":2}')
    worker = Worker(
        settings(), database, object(), FakeCache(), processor  # type: ignore[arg-type]
    )
    await worker.handle_message(message)  # type: ignore[arg-type]
    assert message.rejected
    assert message.requeue is False
    assert not message.acked


@pytest.mark.asyncio
async def test_oversized_command_is_dead_lettered_before_json_parse(
    tmp_path: Path,
) -> None:
    database = FakeDatabase()
    processor = FakeProcessor(tmp_path / "bundle")
    message = FakeMessage(b"x" * (16 * 1024 + 1))
    worker = Worker(
        settings(), database, object(), FakeCache(), processor  # type: ignore[arg-type]
    )
    await worker.handle_message(message)  # type: ignore[arg-type]
    assert message.rejected
    assert message.requeue is False
    assert processor.calls == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("error", "expected_status"),
    [
        (CorruptSourceError("bad input"), "failed"),
        (RuntimeError("temporary infrastructure failure"), "retrying"),
    ],
)
async def test_failure_is_persisted_before_ack(
    tmp_path: Path, error: Exception, expected_status: str
) -> None:
    database = FakeDatabase()
    processor = FakeProcessor(tmp_path / "bundle", error=error)
    message = FakeMessage(command_body(database.job_id))
    original_ack = message.ack

    async def ordered_ack() -> None:
        assert database.events[-1] == expected_status
        await original_ack()

    message.ack = ordered_ack  # type: ignore[method-assign]
    worker = Worker(
        settings(), database, object(), FakeCache(), processor  # type: ignore[arg-type]
    )
    await worker.handle_message(message)  # type: ignore[arg-type]
    assert message.acked
    assert database.job["status"] == expected_status
    assert processor.cleaned is (expected_status == "failed")
