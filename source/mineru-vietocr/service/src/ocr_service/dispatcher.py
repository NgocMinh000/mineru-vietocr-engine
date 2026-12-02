from __future__ import annotations

import asyncio
import json
import logging

from prometheus_client import start_http_server

from .broker import Broker
from .cache import StatusCache
from .database import Database
from .logging_utils import configure_logging
from .metrics import COMMAND_QUEUE_DEPTH, OUTBOX_PENDING
from .settings import get_settings


def decode_payload(value: object) -> dict:
    if isinstance(value, str):
        value = json.loads(value)
    if not isinstance(value, dict):
        raise TypeError("outbox payload must be a JSON object")
    return value


async def run() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    logger = logging.getLogger("ocr.dispatcher")
    database = Database(settings)
    broker = Broker(settings)
    cache = StatusCache(settings)
    try:
        await database.connect()
        if not await database.ping():
            raise RuntimeError("PostgreSQL readiness check failed")
        await broker.connect()
        if not await broker.ping():
            raise RuntimeError("RabbitMQ readiness check failed")
        start_http_server(settings.dispatcher_metrics_port)
        last_reconcile = 0.0
        while True:
            events = await database.claim_outbox_batch(settings.dispatcher_id)
            OUTBOX_PENDING.set(await database.outbox_pending_count())
            for event in events:
                try:
                    await broker.publish(
                        event["exchange_name"],
                        event["routing_key"],
                        decode_payload(event["payload"]),
                    )
                    await database.mark_outbox_published(
                        event["id"], settings.dispatcher_id
                    )
                except Exception as exc:
                    logger.exception("outbox publish failed", extra={"event_id": event["id"]})
                    await database.release_outbox(
                        event["id"], settings.dispatcher_id, str(exc)
                    )

            try:
                COMMAND_QUEUE_DEPTH.set(await broker.command_queue_depth())
            except Exception:
                logger.exception("failed to read RabbitMQ command queue depth")

            now = asyncio.get_running_loop().time()
            if now - last_reconcile >= settings.reconcile_interval_seconds:
                recovered = await database.recover_expired_jobs()
                if recovered:
                    logger.warning("recovered expired OCR leases: %s", recovered)
                await cache.safe_heartbeat_worker(settings.dispatcher_id)
                last_reconcile = now
            await asyncio.sleep(settings.dispatcher_poll_seconds)
    finally:
        await cache.close()
        await broker.close()
        await database.close()


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
