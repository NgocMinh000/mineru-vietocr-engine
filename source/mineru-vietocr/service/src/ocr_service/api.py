from __future__ import annotations

import asyncio
import logging
import secrets
from contextlib import asynccontextmanager
from collections.abc import AsyncIterator, Callable
from typing import Annotated
from uuid import UUID

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Request, status
from fastapi.responses import JSONResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .cache import StatusCache
from .contracts import (
    CreateJobRequest,
    CreateJobResponse,
    JobStatus,
    JobView,
    ResultView,
    SUPPORTED_SOURCE_EXTENSIONS,
    TERMINAL_STATUSES,
)
from .database import Database, IdempotencyConflictError
from .errors import ServiceError
from .logging_utils import configure_logging
from .metrics import JOBS_CREATED, JOBS_REUSED
from .settings import Settings, get_settings
from .storage import ObjectStorage


class RequestBodyLimitMiddleware:
    """Reject oversized API bodies before JSON parsing allocates unbounded memory."""

    def __init__(self, app: Callable, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: dict, receive: Callable, send: Callable) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        configured = getattr(getattr(scope.get("app"), "state", None), "settings", None)
        max_bytes = (
            configured.max_api_body_bytes if configured is not None else self.max_bytes
        )
        headers = {key.lower(): value for key, value in scope.get("headers", [])}
        content_length = headers.get(b"content-length")
        if content_length is not None:
            try:
                declared_length = int(content_length)
            except ValueError:
                await self._reject(send, 400, "INVALID_CONTENT_LENGTH")
                return
            if declared_length < 0:
                await self._reject(send, 400, "INVALID_CONTENT_LENGTH")
                return
            if declared_length > max_bytes:
                await self._reject(send, 413, "REQUEST_BODY_TOO_LARGE")
                return

        buffered: list[dict] = []
        total = 0
        while True:
            message = await receive()
            buffered.append(message)
            if message["type"] != "http.request":
                break
            total += len(message.get("body", b""))
            if total > max_bytes:
                await self._reject(send, 413, "REQUEST_BODY_TOO_LARGE")
                return
            if not message.get("more_body", False):
                break

        index = 0

        async def replay() -> dict:
            nonlocal index
            if index < len(buffered):
                message = buffered[index]
                index += 1
                return message
            return await receive()

        async def secure_send(message: dict) -> None:
            if message["type"] == "http.response.start":
                response_headers = list(message.get("headers", []))
                response_headers.extend(
                    [
                        (b"x-content-type-options", b"nosniff"),
                        (b"cache-control", b"no-store"),
                    ]
                )
                message["headers"] = response_headers
            await send(message)

        await self.app(scope, replay, secure_send)

    @staticmethod
    async def _reject(send: Callable, status_code: int, code: str) -> None:
        body = (
            '{"detail":{"code":"' + code + '","message":"request body rejected"}}'
        ).encode("utf-8")
        await send(
            {
                "type": "http.response.start",
                "status": status_code,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode("ascii")),
                    (b"x-content-type-options", b"nosniff"),
                    (b"cache-control", b"no-store"),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})


def job_view(row: dict) -> JobView:
    return JobView.model_validate(row)


def require_service_token(
    authorization: Annotated[str | None, Header()] = None,
    settings: Settings = Depends(get_settings),
) -> None:
    if settings.internal_token is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "SERVICE_MISCONFIGURED"},
        )
    expected = f"Bearer {settings.internal_token}"
    if authorization is None or not secrets.compare_digest(authorization, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "UNAUTHORIZED", "message": "invalid service token"},
            headers={"WWW-Authenticate": "Bearer"},
        )


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    if settings.internal_token is None:
        raise RuntimeError("OCR_INTERNAL_TOKEN must be configured for the API")
    database = Database(settings)
    cache = StatusCache(settings)
    storage = ObjectStorage(settings)
    await database.connect()
    app.state.settings = settings
    app.state.database = database
    app.state.cache = cache
    app.state.storage = storage
    try:
        yield
    finally:
        await cache.close()
        await database.close()


app = FastAPI(
    title="MinerU-VietOCR Service",
    version="0.1.0",
    description="Internal durable document-level OCR submission and status API.",
    lifespan=lifespan,
)
app.add_middleware(
    RequestBodyLimitMiddleware,
    max_bytes=64 * 1024,
)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=get_settings().trusted_hosts)


def database(request: Request) -> Database:
    return request.app.state.database


def cache(request: Request) -> StatusCache:
    return request.app.state.cache


def storage(request: Request) -> ObjectStorage:
    return request.app.state.storage


@app.exception_handler(ServiceError)
async def service_error_handler(_request: Request, exc: ServiceError) -> JSONResponse:
    status_by_code = {
        "SOURCE_NOT_FOUND": 404,
        "SOURCE_FORBIDDEN": 403,
        "SOURCE_TOO_LARGE": 413,
        "UNSUPPORTED_FORMAT": 415,
        "SOURCE_CHANGED": 409,
    }
    status_code = status_by_code.get(exc.code, 503 if exc.retryable else 422)
    return JSONResponse(
        status_code=status_code,
        content={"detail": {"code": exc.code, "message": str(exc)}},
    )


@app.post(
    "/v1/ocr/jobs",
    status_code=202,
    response_model=CreateJobResponse,
    dependencies=[Depends(require_service_token)],
)
async def create_job(
    payload: CreateJobRequest,
    request: Request,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    db: Database = Depends(database),
    object_storage: ObjectStorage = Depends(storage),
    status_cache: StatusCache = Depends(cache),
) -> CreateJobResponse:
    if (
        not idempotency_key
        or not (8 <= len(idempotency_key) <= 255)
        or not idempotency_key.strip()
        or any(ord(character) < 32 or ord(character) == 127 for character in idempotency_key)
    ):
        raise HTTPException(
            status_code=400,
            detail={
                "code": "INVALID_IDEMPOTENCY_KEY",
                "message": "Idempotency-Key must contain 8 to 255 characters",
            },
        )

    request_hash = payload.request_hash()
    existing = await db.get_job_by_idempotency_key(idempotency_key)
    if existing is not None:
        if existing["request_hash"] != request_hash:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "IDEMPOTENCY_CONFLICT",
                    "message": (
                        "Idempotency-Key was already used with a different request"
                    ),
                },
            )
        await status_cache.safe_set_job(existing)
        JOBS_REUSED.inc()
        view = job_view(existing)
        logging.getLogger("ocr.api").info(
            "OCR job idempotently reused",
            extra={
                "job_id": view.id,
                "document_id": view.document_id,
                "status": view.status,
                "correlation_id": view.id,
            },
        )
        return CreateJobResponse(
            job=view,
            reused=True,
            status_url=str(request.url_for("get_job", job_id=view.id)),
            result_url=str(request.url_for("get_result", job_id=view.id)),
        )

    if payload.source_extension not in SUPPORTED_SOURCE_EXTENSIONS:
        raise HTTPException(
            status_code=415,
            detail={
                "code": "UNSUPPORTED_FORMAT",
                "message": f"unsupported source extension: {payload.source_extension or '(none)'}",
            },
        )

    metadata = await asyncio.to_thread(
        object_storage.head_source,
        bucket=payload.source.bucket,
        object_key=payload.source.object_key,
        version_id=payload.source.version_id,
        expected_etag=payload.source.etag,
    )

    resolved_source = metadata.as_request_source()
    try:
        row, reused = await db.create_job(
            document_id=payload.document_id,
            idempotency_key=idempotency_key,
            request_hash=request_hash,
            source=resolved_source,
            parse_method=payload.parse_method,
        )
    except IdempotencyConflictError as exc:
        raise HTTPException(
            status_code=409,
            detail={"code": "IDEMPOTENCY_CONFLICT", "message": str(exc)},
        ) from exc

    await status_cache.safe_set_job(row)
    if reused:
        JOBS_REUSED.inc()
    else:
        JOBS_CREATED.inc()
    view = job_view(row)
    logging.getLogger("ocr.api").info(
        "OCR job reused after concurrent create" if reused else "OCR job created",
        extra={
            "job_id": view.id,
            "document_id": view.document_id,
            "status": view.status,
            "correlation_id": view.id,
        },
    )
    return CreateJobResponse(
        job=view,
        reused=reused,
        status_url=str(request.url_for("get_job", job_id=view.id)),
        result_url=str(request.url_for("get_result", job_id=view.id)),
    )


@app.get(
    "/v1/ocr/jobs/{job_id}",
    response_model=JobView,
    dependencies=[Depends(require_service_token)],
)
async def get_job(
    job_id: UUID,
    db: Database = Depends(database),
    status_cache: StatusCache = Depends(cache),
) -> JobView:
    cached = await status_cache.safe_get_job(job_id)
    if cached is not None:
        return JobView.model_validate(cached)
    row = await db.get_job(job_id)
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "JOB_NOT_FOUND"})
    await status_cache.safe_set_job(row)
    return job_view(row)


@app.get(
    "/v1/ocr/jobs/{job_id}/result",
    response_model=ResultView,
    dependencies=[Depends(require_service_token)],
)
async def get_result(
    job_id: UUID,
    db: Database = Depends(database),
    settings: Settings = Depends(get_settings),
) -> ResultView | Response:
    row = await db.get_job(job_id)
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "JOB_NOT_FOUND"})
    current_status = JobStatus(row["status"])
    if current_status == JobStatus.COMPLETED:
        summary = row["result_summary"] or {}
        return ResultView(
            job_id=row["id"],
            document_id=row["document_id"],
            status=current_status,
            manifest_bucket=settings.results_bucket,
            manifest_object_key=row["result_manifest_key"],
            manifest=summary.get("manifest", {}),
            processor=summary["processor"],
            detected_format=summary["detected_format"],
            metrics=summary.get("metrics", {}),
            artifacts=summary.get("artifacts", {}),
        )
    if current_status in TERMINAL_STATUSES:
        raise HTTPException(
            status_code=409,
            detail={
                "code": row.get("error_code") or current_status.value.upper(),
                "message": row.get("error_message") or current_status.value,
            },
        )
    return JSONResponse(
        status_code=202,
        content={"job_id": str(job_id), "status": current_status.value},
    )


@app.post(
    "/v1/ocr/jobs/{job_id}/cancel",
    response_model=JobView,
    dependencies=[Depends(require_service_token)],
)
async def cancel_job(
    job_id: UUID,
    db: Database = Depends(database),
    status_cache: StatusCache = Depends(cache),
) -> JobView:
    current = await db.get_job(job_id)
    if current is None:
        raise HTTPException(status_code=404, detail={"code": "JOB_NOT_FOUND"})
    row = await db.cancel_job(job_id)
    if row is None:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "JOB_NOT_CANCELABLE",
                "message": "only queued or retrying jobs can be canceled",
            },
        )
    await status_cache.safe_set_job(row)
    view = job_view(row)
    logging.getLogger("ocr.api").info(
        "OCR job canceled",
        extra={
            "job_id": view.id,
            "document_id": view.document_id,
            "status": view.status,
            "correlation_id": view.id,
        },
    )
    return view


@app.get("/health/live")
async def liveness() -> dict[str, str]:
    return {"status": "alive"}


@app.get("/health/ready")
async def readiness(request: Request) -> Response:
    checks: dict[str, bool] = {}
    try:
        checks["postgres"] = await request.app.state.database.ping()
    except Exception:
        checks["postgres"] = False
    try:
        checks["redis"] = await request.app.state.cache.ping()
    except Exception:
        checks["redis"] = False
    try:
        checks["minio"] = await asyncio.to_thread(request.app.state.storage.ping)
    except Exception:
        checks["minio"] = False
    ready = checks["postgres"] and checks["minio"]
    return JSONResponse(
        status_code=200 if ready else 503,
        content={"status": "ready" if ready else "unready", "checks": checks},
    )


@app.get("/metrics")
async def metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


def main() -> None:
    # Container port is exposed only on loopback/reverse proxy by compose.
    settings = get_settings()
    configure_logging(settings.log_level)
    uvicorn.run(
        "ocr_service.api:app",
        host=settings.api_bind_host,
        port=8080,
        log_config=None,
    )


if __name__ == "__main__":
    main()
