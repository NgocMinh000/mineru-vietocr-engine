from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import asyncpg

from .contracts import EventEnvelope, JobStatus
from .settings import Settings


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _command_payload(job_id: UUID) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "event_id": str(uuid4()),
        "job_id": str(job_id),
        "command": "process_ocr",
    }


class IdempotencyConflictError(RuntimeError):
    pass


class Database:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.pool: asyncpg.Pool | None = None

    async def connect(self) -> None:
        async def configure_connection(connection: asyncpg.Connection) -> None:
            for type_name in ("json", "jsonb"):
                await connection.set_type_codec(
                    type_name,
                    schema="pg_catalog",
                    encoder=json.dumps,
                    decoder=json.loads,
                )

        self.pool = await asyncpg.create_pool(
            self.settings.database_url,
            min_size=1,
            max_size=10,
            command_timeout=30,
            init=configure_connection,
        )

    async def close(self) -> None:
        if self.pool is not None:
            await self.pool.close()
            self.pool = None

    def _pool(self) -> asyncpg.Pool:
        if self.pool is None:
            raise RuntimeError("database is not connected")
        return self.pool

    async def ping(self) -> bool:
        return bool(await self._pool().fetchval("SELECT true"))

    async def create_job(
        self,
        *,
        document_id: str,
        idempotency_key: str,
        request_hash: str,
        source: dict[str, Any],
        parse_method: str,
    ) -> tuple[dict[str, Any], bool]:
        job_id = uuid4()
        outbox_id = uuid4()
        payload = _command_payload(job_id)
        async with self._pool().acquire() as connection:
            async with connection.transaction():
                # Serialize equal idempotency keys without blocking unrelated keys.
                await connection.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended($1, 0))",
                    idempotency_key,
                )
                existing = await connection.fetchrow(
                    "SELECT * FROM ocr_jobs WHERE idempotency_key = $1 FOR UPDATE",
                    idempotency_key,
                )
                if existing is not None:
                    if existing["request_hash"] != request_hash:
                        raise IdempotencyConflictError(
                            "Idempotency-Key was already used with a different request"
                        )
                    return dict(existing), True

                row = await connection.fetchrow(
                    """
                    INSERT INTO ocr_jobs (
                        id, document_id, idempotency_key, request_hash,
                        source_bucket, source_object_key, source_version_id,
                        source_etag, source_size_bytes, source_content_type,
                        parse_method, status, max_attempts
                    ) VALUES (
                        $1, $2, $3, $4, $5, $6, $7, $8, $9, $10,
                        $11, 'queued', $12
                    )
                    RETURNING *
                    """,
                    job_id,
                    document_id,
                    idempotency_key,
                    request_hash,
                    source["bucket"],
                    source["object_key"],
                    source.get("version_id"),
                    source["etag"],
                    source["size"],
                    source.get("content_type"),
                    parse_method,
                    self.settings.max_attempts,
                )
                await connection.execute(
                    """
                    INSERT INTO outbox_events (
                        id, aggregate_id, event_type, exchange_name,
                        routing_key, payload, available_at
                    ) VALUES ($1, $2, 'ocr.command.process.v1', $3, $4, $5::jsonb, now())
                    """,
                    outbox_id,
                    job_id,
                    self.settings.command_exchange,
                    self.settings.command_routing_key,
                    payload,
                )
        return dict(row), False

    async def get_job(self, job_id: UUID) -> dict[str, Any] | None:
        row = await self._pool().fetchrow("SELECT * FROM ocr_jobs WHERE id = $1", job_id)
        return dict(row) if row is not None else None

    async def get_job_by_idempotency_key(
        self, idempotency_key: str
    ) -> dict[str, Any] | None:
        row = await self._pool().fetchrow(
            "SELECT * FROM ocr_jobs WHERE idempotency_key = $1",
            idempotency_key,
        )
        return dict(row) if row is not None else None

    async def cancel_job(self, job_id: UUID) -> dict[str, Any] | None:
        async with self._pool().acquire() as connection:
            async with connection.transaction():
                row = await connection.fetchrow(
                    """
                    UPDATE ocr_jobs
                    SET status = 'canceled', completed_at = now(), updated_at = now(),
                        error_code = NULL, error_message = NULL
                    WHERE id = $1 AND status IN ('queued', 'retrying')
                    RETURNING *
                    """,
                    job_id,
                )
                if row is None:
                    return None
                await self._insert_terminal_event(connection, dict(row))
                return dict(row)

    async def claim_job(self, job_id: UUID, worker_id: str) -> dict[str, Any] | None:
        async with self._pool().acquire() as connection:
            async with connection.transaction():
                row = await connection.fetchrow(
                    """
                    UPDATE ocr_jobs
                    SET status = 'processing', attempt_count = attempt_count + 1,
                        lease_owner = $2,
                        lease_expires_at = now() + ($3 * interval '1 second'),
                        heartbeat_at = now(), started_at = COALESCE(started_at, now()),
                        updated_at = now(), error_code = NULL, error_message = NULL
                    WHERE id = $1 AND status IN ('queued', 'retrying')
                    RETURNING *
                    """,
                    job_id,
                    worker_id,
                    self.settings.lease_seconds,
                )
                if row is None:
                    return None
                await connection.execute(
                    """
                    INSERT INTO ocr_attempts (job_id, attempt_number, worker_id, started_at)
                    VALUES ($1, $2, $3, now())
                    ON CONFLICT (job_id, attempt_number) DO NOTHING
                    """,
                    job_id,
                    row["attempt_count"],
                    worker_id,
                )
                return dict(row)

    async def heartbeat(self, job_id: UUID, worker_id: str) -> bool:
        status = await self._pool().execute(
            """
            UPDATE ocr_jobs
            SET heartbeat_at = now(),
                lease_expires_at = now() + ($3 * interval '1 second'),
                updated_at = now()
            WHERE id = $1 AND lease_owner = $2
              AND status IN ('processing', 'storing')
            """,
            job_id,
            worker_id,
            self.settings.lease_seconds,
        )
        return status == "UPDATE 1"

    async def mark_storing(
        self,
        job_id: UUID,
        worker_id: str,
        *,
        detected_format: str,
        processor: str,
    ) -> bool:
        status = await self._pool().execute(
            """
            UPDATE ocr_jobs
            SET status = 'storing', detected_format = $3, processor = $4,
                updated_at = now()
            WHERE id = $1 AND lease_owner = $2 AND status = 'processing'
            """,
            job_id,
            worker_id,
            detected_format,
            processor,
        )
        return status == "UPDATE 1"

    async def complete_job(
        self,
        job_id: UUID,
        worker_id: str,
        *,
        manifest_key: str,
        result: dict[str, Any],
    ) -> dict[str, Any]:
        async with self._pool().acquire() as connection:
            async with connection.transaction():
                row = await connection.fetchrow(
                    """
                    UPDATE ocr_jobs
                    SET status = 'completed', result_manifest_key = $3,
                        result_summary = $4::jsonb, lease_owner = NULL,
                        lease_expires_at = NULL, heartbeat_at = NULL,
                        completed_at = now(), updated_at = now()
                    WHERE id = $1 AND lease_owner = $2 AND status = 'storing'
                    RETURNING *
                    """,
                    job_id,
                    worker_id,
                    manifest_key,
                    result,
                )
                if row is None:
                    raise RuntimeError("job lease was lost before completion")
                await connection.execute(
                    """
                    UPDATE ocr_attempts
                    SET status = 'completed', completed_at = now(), metrics = $3::jsonb
                    WHERE job_id = $1 AND attempt_number = $2
                    """,
                    job_id,
                    row["attempt_count"],
                    result.get("metrics", {}),
                )
                await self._insert_terminal_event(connection, dict(row))
                return dict(row)

    async def fail_or_retry(
        self,
        job_id: UUID,
        worker_id: str,
        *,
        error_code: str,
        error_message: str,
        retryable: bool,
        gpu_oom: bool = False,
        require_expired_lease: bool = False,
    ) -> dict[str, Any]:
        async with self._pool().acquire() as connection:
            async with connection.transaction():
                current = await connection.fetchrow(
                    """
                    SELECT *,
                           COALESCE(lease_expires_at < now(), false) AS lease_is_expired
                    FROM ocr_jobs
                    WHERE id = $1
                    FOR UPDATE
                    """,
                    job_id,
                )
                if current is None:
                    raise RuntimeError("job does not exist")
                if current["lease_owner"] != worker_id:
                    raise RuntimeError("job lease was lost")
                if require_expired_lease and (
                    current["status"] not in {"processing", "storing"}
                    or not current["lease_is_expired"]
                ):
                    # The worker may have renewed its lease after the dispatcher
                    # selected the candidate but before this row lock was acquired.
                    raise RuntimeError("job lease is no longer expired")

                oom_count = current["oom_count"] + (1 if gpu_oom else 0)
                allow_oom_retry = not gpu_oom or oom_count <= 1
                should_retry = (
                    retryable
                    and allow_oom_retry
                    and current["attempt_count"] < current["max_attempts"]
                )
                next_status = "retrying" if should_retry else "failed"
                completed_at = None if should_retry else utcnow()
                row = await connection.fetchrow(
                    """
                    UPDATE ocr_jobs
                    SET status = $2, error_code = $3, error_message = $4,
                        oom_count = $5, lease_owner = NULL,
                        lease_expires_at = NULL, heartbeat_at = NULL,
                        completed_at = $6, updated_at = now()
                    WHERE id = $1
                    RETURNING *
                    """,
                    job_id,
                    next_status,
                    error_code,
                    error_message[:4000],
                    oom_count,
                    completed_at,
                )
                await connection.execute(
                    """
                    UPDATE ocr_attempts
                    SET status = $3, completed_at = now(), error_code = $4,
                        error_message = $5
                    WHERE job_id = $1 AND attempt_number = $2
                    """,
                    job_id,
                    current["attempt_count"],
                    next_status,
                    error_code,
                    error_message[:4000],
                )

                if should_retry:
                    delay_index = min(
                        current["attempt_count"] - 1,
                        len(self.settings.retry_delays) - 1,
                    )
                    await self._insert_command(
                        connection,
                        job_id,
                        delay_seconds=self.settings.retry_delays[delay_index],
                    )
                else:
                    await self._insert_terminal_event(connection, dict(row))
                return dict(row)

    async def recover_expired_jobs(self) -> int:
        rows = await self._pool().fetch(
            """
            SELECT id, lease_owner FROM ocr_jobs
            WHERE status IN ('processing', 'storing')
              AND lease_expires_at < now()
            LIMIT 100
            """
        )
        recovered = 0
        for row in rows:
            try:
                await self.fail_or_retry(
                    row["id"],
                    row["lease_owner"],
                    error_code="WORKER_LEASE_EXPIRED",
                    error_message="Worker lease expired before completion",
                    retryable=True,
                    require_expired_lease=True,
                )
                recovered += 1
            except RuntimeError:
                continue
        return recovered

    async def claim_outbox_batch(
        self, dispatcher_id: str, limit: int = 50
    ) -> list[dict[str, Any]]:
        rows = await self._pool().fetch(
            """
            WITH candidates AS (
                SELECT id FROM outbox_events
                WHERE published_at IS NULL AND available_at <= now()
                  AND (locked_until IS NULL OR locked_until < now())
                ORDER BY created_at
                FOR UPDATE SKIP LOCKED
                LIMIT $1
            )
            UPDATE outbox_events AS event
            SET locked_by = $2,
                locked_until = now() + ($3 * interval '1 second'),
                publish_attempts = publish_attempts + 1
            FROM candidates
            WHERE event.id = candidates.id
            RETURNING event.*
            """,
            limit,
            dispatcher_id,
            self.settings.outbox_lock_seconds,
        )
        return [dict(row) for row in rows]

    async def outbox_pending_count(self) -> int:
        return int(
            await self._pool().fetchval(
                "SELECT count(*) FROM outbox_events WHERE published_at IS NULL"
            )
        )

    async def mark_outbox_published(self, event_id: UUID, dispatcher_id: str) -> None:
        await self._pool().execute(
            """
            UPDATE outbox_events
            SET published_at = now(), locked_by = NULL, locked_until = NULL,
                last_error = NULL
            WHERE id = $1 AND locked_by = $2
            """,
            event_id,
            dispatcher_id,
        )

    async def release_outbox(
        self, event_id: UUID, dispatcher_id: str, error: str
    ) -> None:
        await self._pool().execute(
            """
            UPDATE outbox_events
            SET locked_by = NULL, locked_until = NULL, last_error = $3,
                available_at = GREATEST(
                    available_at, now() + ($4 * interval '1 second')
                )
            WHERE id = $1 AND locked_by = $2
            """,
            event_id,
            dispatcher_id,
            error[:4000],
            self.settings.outbox_retry_seconds,
        )

    async def _insert_command(
        self,
        connection: asyncpg.Connection,
        job_id: UUID,
        *,
        delay_seconds: int,
    ) -> None:
        await connection.execute(
            """
            INSERT INTO outbox_events (
                id, aggregate_id, event_type, exchange_name,
                routing_key, payload, available_at
            ) VALUES (
                $1, $2, 'ocr.command.process.v1', $3, $4, $5::jsonb,
                now() + ($6 * interval '1 second')
            )
            """,
            uuid4(),
            job_id,
            self.settings.command_exchange,
            self.settings.command_routing_key,
            _command_payload(job_id),
            delay_seconds,
        )

    async def _insert_terminal_event(
        self, connection: asyncpg.Connection, job: dict[str, Any]
    ) -> None:
        event_type = f"ocr.job.{job['status']}.v1"
        event = EventEnvelope(
            event_id=uuid4(),
            event_type=event_type,
            occurred_at=utcnow(),
            job_id=job["id"],
            document_id=job["document_id"],
            status=JobStatus(job["status"]),
            result_manifest_key=job.get("result_manifest_key"),
            error_code=job.get("error_code"),
        )
        await connection.execute(
            """
            INSERT INTO outbox_events (
                id, aggregate_id, event_type, exchange_name,
                routing_key, payload, available_at
            ) VALUES ($1, $2, $3, $4, $3, $5::jsonb, now())
            """,
            event.event_id,
            job["id"],
            event_type,
            self.settings.event_exchange,
            event.model_dump(mode="json"),
        )


async def apply_migrations(database_url: str, migrations_dir: Path) -> None:
    connection = await asyncpg.connect(database_url)
    try:
        await connection.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version text PRIMARY KEY,
                applied_at timestamptz NOT NULL DEFAULT now()
            )
            """
        )
        for migration in sorted(migrations_dir.glob("*.sql")):
            applied = await connection.fetchval(
                "SELECT true FROM schema_migrations WHERE version = $1",
                migration.name,
            )
            if applied:
                continue
            async with connection.transaction():
                await connection.execute(migration.read_text(encoding="utf-8"))
                await connection.execute(
                    "INSERT INTO schema_migrations (version) VALUES ($1)",
                    migration.name,
                )
    finally:
        await connection.close()
