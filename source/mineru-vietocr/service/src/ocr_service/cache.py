from __future__ import annotations

import json
import logging
from typing import Any
from uuid import UUID

from redis.asyncio import Redis

from .settings import Settings
from .contracts import JobView


logger = logging.getLogger("ocr.cache")


class StatusCache:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.redis = Redis.from_url(settings.redis_url, decode_responses=True)

    async def close(self) -> None:
        await self.redis.aclose()

    async def ping(self) -> bool:
        return bool(await self.redis.ping())

    async def set_job(self, job: dict[str, Any], ttl_seconds: int = 15) -> None:
        payload = JobView.model_validate(job).model_dump(mode="json")
        await self.redis.setex(
            f"ocr:job:{job['id']}", ttl_seconds, json.dumps(payload)
        )

    async def get_job(self, job_id: UUID) -> dict[str, Any] | None:
        payload = await self.redis.get(f"ocr:job:{job_id}")
        if payload is None:
            return None
        value = json.loads(payload)
        return value if isinstance(value, dict) else None

    async def heartbeat_worker(self, worker_id: str, ttl_seconds: int = 90) -> None:
        await self.redis.setex(f"ocr:worker:{worker_id}", ttl_seconds, "ready")

    async def safe_set_job(self, job: dict[str, Any]) -> None:
        try:
            await self.set_job(job)
        except Exception:
            logger.warning("Redis status cache write failed", exc_info=True)

    async def safe_get_job(self, job_id: UUID) -> dict[str, Any] | None:
        try:
            return await self.get_job(job_id)
        except Exception:
            logger.warning("Redis status cache read failed", exc_info=True)
            return None

    async def safe_heartbeat_worker(self, worker_id: str) -> None:
        try:
            await self.heartbeat_worker(worker_id)
        except Exception:
            logger.warning("Redis worker heartbeat failed", exc_info=True)
