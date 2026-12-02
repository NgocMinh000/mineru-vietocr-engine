from __future__ import annotations

import asyncio
import logging
import os
import shutil
import signal
import tempfile
import time
import unicodedata
from contextlib import suppress
from pathlib import Path
from typing import Any

from aio_pika import IncomingMessage
from pydantic import ValidationError
from prometheus_client import start_http_server

from .broker import Broker
from .cache import StatusCache
from .contracts import CommandMessage, JobStatus
from .database import Database
from .errors import GpuOutOfMemoryError, RetryableServiceError, ServiceError
from .metrics import (
    ARTIFACT_BYTES,
    DOCUMENT_PAGES,
    JOB_DURATION,
    JOBS_COMPLETED,
    JOBS_FAILED,
    JOBS_RETRIED,
    WORKER_READY,
    GPU_MEMORY_ALLOCATED,
    GPU_MEMORY_RESERVED,
)
from .logging_utils import configure_logging
from .model_init import mineru_pipeline_configured
from .processing import DocumentProcessor, PreparedBundle, verify_weights
from .settings import Settings, get_settings
from .storage import ObjectStorage


def configure_mineru_environment(settings: Settings) -> None:
    os.environ["MINERU_TOOLS_CONFIG_JSON"] = str(settings.mineru_config)
    os.environ["MINERU_MODEL_SOURCE"] = "local"
    os.environ["MINERU_PROCESSING_WINDOW_SIZE"] = os.getenv(
        "MINERU_PROCESSING_WINDOW_SIZE", "16"
    )
    os.environ["MINERU_VIETOCR_CONFIG"] = "vgg_transformer"
    os.environ["MINERU_VIETOCR_WEIGHTS"] = str(settings.vietocr_weights)
    os.environ["MINERU_VIETOCR_DEVICE"] = "cuda:0"
    os.environ["MINERU_VIETOCR_BATCH_SIZE"] = os.getenv(
        "MINERU_VIETOCR_BATCH_SIZE", "16"
    )
    os.environ["MINERU_VIETOCR_BEAMSEARCH"] = "false"
    # Runtime inference must use the model volume prepared by model-init. These
    # flags make a missing Hugging Face asset fail locally instead of attempting
    # an undeclared production egress request.
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"


def run_warmup(settings: Settings) -> None:
    verify_weights(settings.vietocr_weights, settings.vietocr_weights_sha256)
    if not mineru_pipeline_configured(settings.mineru_config):
        raise RuntimeError(
            f"MinerU pipeline model config/directories are unavailable: {settings.mineru_config}"
        )
    if not settings.warmup_enabled:
        return
    if not settings.warmup_image.is_file() or not settings.warmup_expected.is_file():
        raise RuntimeError("warm-up fixture or expected Markdown is missing")

    from mineru.cli.common import do_parse, read_fn

    warmup_root = Path(tempfile.mkdtemp(prefix="mineru-vietocr-warmup-"))
    try:
        do_parse(
            output_dir=str(warmup_root),
            pdf_file_names=["warmup"],
            pdf_bytes_list=[read_fn(settings.warmup_image, file_suffix="png")],
            p_lang_list=["vi"],
            backend="pipeline",
            parse_method="ocr",
            formula_enable=True,
            table_enable=True,
            f_draw_layout_bbox=False,
            f_draw_span_bbox=False,
            f_dump_md=True,
            f_dump_middle_json=False,
            f_dump_model_output=False,
            f_dump_orig_pdf=False,
            f_dump_content_list=True,
        )
        outputs = sorted(warmup_root.rglob("warmup.md"))
        if len(outputs) != 1:
            raise RuntimeError("warm-up did not produce exactly one Markdown result")
        actual = unicodedata.normalize("NFC", outputs[0].read_text(encoding="utf-8")).strip()
        expected = unicodedata.normalize(
            "NFC", settings.warmup_expected.read_text(encoding="utf-8")
        ).strip()
        if actual != expected or "�" in actual or "□" in actual:
            raise RuntimeError("warm-up Vietnamese OCR output did not match the fixture")
    finally:
        shutil.rmtree(warmup_root, ignore_errors=True)


def verify_gpu_available() -> None:
    import torch

    if not torch.cuda.is_available():
        raise RuntimeError("CUDA GPU is not available to the OCR worker")


def update_gpu_metrics() -> None:
    try:
        import torch

        GPU_MEMORY_ALLOCATED.set(torch.cuda.memory_allocated())
        GPU_MEMORY_RESERVED.set(torch.cuda.memory_reserved())
    except Exception:
        GPU_MEMORY_ALLOCATED.set(0)
        GPU_MEMORY_RESERVED.set(0)


def classify_exception(exc: Exception) -> tuple[str, bool, bool]:
    if isinstance(exc, ServiceError):
        return exc.code, exc.retryable, isinstance(exc, GpuOutOfMemoryError)
    message = str(exc).lower()
    if "cuda" in message and "out of memory" in message:
        return "GPU_OOM", True, True
    if isinstance(exc, TimeoutError):
        return "WORKER_TIMEOUT", True, False
    return "WORKER_ERROR", True, False


class Worker:
    def __init__(
        self,
        settings: Settings,
        database: Database,
        broker: Broker,
        cache: StatusCache,
        processor: DocumentProcessor,
    ) -> None:
        self.settings = settings
        self.database = database
        self.broker = broker
        self.cache = cache
        self.processor = processor
        self.logger = logging.getLogger("ocr.worker")
        self.exit_after_message = False

    async def handle_message(self, message: IncomingMessage) -> None:
        if len(message.body) > self.settings.max_command_bytes:
            self.logger.error("OCR command message exceeds byte limit")
            await message.reject(requeue=False)
            return
        try:
            command = CommandMessage.model_validate_json(message.body)
        except ValidationError:
            self.logger.exception("invalid OCR command message")
            await message.reject(requeue=False)
            return

        existing = await self.database.get_job(command.job_id)
        if existing is None:
            self.logger.error("command references missing job", extra={"job_id": command.job_id})
            await message.reject(requeue=False)
            return
        if JobStatus(existing["status"]) in {
            JobStatus.COMPLETED,
            JobStatus.FAILED,
            JobStatus.CANCELED,
            JobStatus.PROCESSING,
            JobStatus.STORING,
        }:
            await message.ack()
            return

        job = await self.database.claim_job(command.job_id, self.settings.worker_id)
        if job is None:
            await message.ack()
            return
        await self.cache.safe_set_job(job)
        log_context = {
            "job_id": job["id"],
            "document_id": job["document_id"],
            "attempt": job["attempt_count"],
            "worker_id": self.settings.worker_id,
            "correlation_id": getattr(message, "correlation_id", None)
            or command.event_id,
        }
        self.logger.info("OCR job claimed", extra=log_context)

        started = time.perf_counter()
        bundle: PreparedBundle | None = None
        heartbeat = asyncio.create_task(self._heartbeat(command.job_id))
        try:
            bundle = await asyncio.wait_for(
                asyncio.to_thread(self.processor.prepare, job),
                timeout=self.settings.hard_timeout_seconds,
            )
            transitioned = await self.database.mark_storing(
                command.job_id,
                self.settings.worker_id,
                detected_format=bundle.detected_format,
                processor=bundle.processor,
            )
            if not transitioned:
                raise RetryableServiceError("job lease was lost before artifact upload")
            remaining_seconds = self.settings.hard_timeout_seconds - (
                time.perf_counter() - started
            )
            if remaining_seconds <= 0:
                raise TimeoutError("document processing exceeded the hard timeout")
            result = await asyncio.wait_for(
                asyncio.to_thread(self.processor.upload, job, bundle),
                timeout=remaining_seconds,
            )
            completed = await self.database.complete_job(
                command.job_id,
                self.settings.worker_id,
                manifest_key=result["manifest_object_key"],
                result=result,
            )
            await self.cache.safe_set_job(completed)
            JOBS_COMPLETED.inc()
            JOB_DURATION.observe(time.perf_counter() - started)
            DOCUMENT_PAGES.observe(bundle.page_count)
            ARTIFACT_BYTES.inc(result["metrics"]["artifact_bytes"])
            self.logger.info("OCR job completed", extra=log_context)
            await message.ack()
        except asyncio.TimeoutError as exc:
            await self._record_failure(message, command.job_id, TimeoutError(str(exc)))
            self.exit_after_message = True
        except Exception as exc:
            await self._record_failure(message, command.job_id, exc)
        finally:
            heartbeat.cancel()
            with suppress(asyncio.CancelledError):
                try:
                    await heartbeat
                except Exception:
                    self.logger.exception(
                        "worker heartbeat task failed",
                        extra={"job_id": command.job_id},
                    )
            if bundle is not None:
                bundle.cleanup()
            update_gpu_metrics()
        if self.exit_after_message:
            self.logger.critical("exiting worker after timeout/GPU OOM for clean restart")
            os.kill(os.getpid(), signal.SIGTERM)

    async def _record_failure(
        self, message: IncomingMessage, job_id: Any, exc: Exception
    ) -> None:
        code, retryable, gpu_oom = classify_exception(exc)
        row = await self.database.fail_or_retry(
            job_id,
            self.settings.worker_id,
            error_code=code,
            error_message=str(exc) or exc.__class__.__name__,
            retryable=retryable,
            gpu_oom=gpu_oom,
        )
        await self.cache.safe_set_job(row)
        if row["status"] == JobStatus.RETRYING.value:
            JOBS_RETRIED.labels(error_code=code).inc()
        else:
            JOBS_FAILED.labels(error_code=code).inc()
            try:
                await asyncio.to_thread(self.processor.cleanup_failed_result, row)
            except Exception:
                self.logger.exception(
                    "failed to remove incomplete final artifacts",
                    extra={"job_id": job_id},
                )
        self.logger.warning(
            "OCR job attempt failed and state was persisted",
            extra={
                "job_id": row["id"],
                "document_id": row["document_id"],
                "attempt": row["attempt_count"],
                "worker_id": self.settings.worker_id,
                "correlation_id": job_id,
                "status": row["status"],
                "error_code": code,
            },
        )
        await message.ack()
        if gpu_oom:
            self.exit_after_message = True

    async def _heartbeat(self, job_id: Any) -> None:
        while True:
            await asyncio.sleep(self.settings.heartbeat_seconds)
            alive = await self.database.heartbeat(job_id, self.settings.worker_id)
            await self.cache.safe_heartbeat_worker(self.settings.worker_id)
            if not alive:
                self.logger.error("job lease heartbeat was rejected", extra={"job_id": job_id})
                return


async def run() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    configure_mineru_environment(settings)

    database = Database(settings)
    broker = Broker(settings)
    cache = StatusCache(settings)
    storage = ObjectStorage(settings)
    processor = DocumentProcessor(settings, storage)
    try:
        await database.connect()
        if not await database.ping():
            raise RuntimeError("PostgreSQL readiness check failed")
        await broker.connect()
        if not await broker.ping():
            raise RuntimeError("RabbitMQ readiness check failed")
        await asyncio.to_thread(storage.ping)
        await asyncio.to_thread(verify_gpu_available)
        await asyncio.to_thread(run_warmup, settings)
        start_http_server(settings.worker_metrics_port)
        worker = Worker(settings, database, broker, cache, processor)
        await cache.safe_heartbeat_worker(settings.worker_id)
        WORKER_READY.set(1)
        await broker.consume(worker.handle_message)
        await asyncio.Future()
    finally:
        WORKER_READY.set(0)
        await cache.close()
        await broker.close()
        await database.close()


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
