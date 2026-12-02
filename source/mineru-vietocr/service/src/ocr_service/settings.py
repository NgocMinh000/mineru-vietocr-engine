from __future__ import annotations

from functools import lru_cache
import ipaddress
from pathlib import Path
import re
import tempfile
from typing import Self

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="OCR_",
        env_file=".env",
        extra="ignore",
    )

    environment: str = "development"
    log_level: str = "INFO"
    api_bind_host: str = "127.0.0.1"
    trusted_hosts_csv: str = "localhost,127.0.0.1,ocr-api,test"
    # Only the API requires this value; migration/model-init can run least-privileged.
    internal_token: str | None = Field(default=None, min_length=32)

    database_url: str = "postgresql://ocr:ocr@postgres:5432/ocr"
    rabbitmq_url: str = "amqp://ocr:ocr@rabbitmq:5672/"
    redis_url: str = "redis://redis:6379/0"

    s3_endpoint_url: str = "http://minio:9000"
    s3_access_key: str = "minioadmin"
    s3_secret_key: str = "minioadmin"
    s3_region: str = "us-east-1"
    s3_use_ssl: bool = False
    s3_connect_timeout_seconds: int = 5
    s3_read_timeout_seconds: int = 120
    source_allowlist: str = "documents:incoming/"
    results_bucket: str = "ocr-results"
    debug_bucket: str = "ocr-debug"

    max_source_bytes: int = 250 * 1024 * 1024
    max_pdf_pages: int = 200
    max_image_pixels: int = 80_000_000
    max_office_entries: int = 10_000
    max_office_uncompressed_bytes: int = 512 * 1024 * 1024
    max_office_compression_ratio: int = 200
    max_api_body_bytes: int = 64 * 1024
    max_command_bytes: int = 16 * 1024
    debug_retention_days: int = 7

    command_exchange: str = "ocr.commands"
    command_queue: str = "ocr.jobs.v1"
    command_routing_key: str = "ocr.process.v1"
    event_exchange: str = "ocr.events"
    dead_exchange: str = "ocr.dead"
    dead_queue: str = "ocr.dead.v1"

    dispatcher_poll_seconds: float = 0.5
    reconcile_interval_seconds: int = 30
    outbox_lock_seconds: int = 30
    outbox_retry_seconds: int = 5
    lease_seconds: int = 120
    heartbeat_seconds: int = 30
    hard_timeout_seconds: int = 3600
    max_attempts: int = 4
    retry_delays_seconds: str = "60,300,1800"
    worker_id: str = "ocr-worker-1"
    dispatcher_id: str = "ocr-dispatcher-1"
    rabbitmq_prefetch: int = 1
    worker_metrics_port: int = 9101
    dispatcher_metrics_port: int = 9102

    output_tmp_root: Path = Path(tempfile.gettempdir()) / "mineru-vietocr-jobs"
    warmup_enabled: bool = True
    warmup_image: Path = Path("/opt/mineru-vietocr/examples/mineru_vi_test.png")
    warmup_expected: Path = Path(
        "/opt/mineru-vietocr/examples/expected/mineru_vi_test.md"
    )
    vietocr_weights: Path = Path("/models/vietocr/vgg_transformer.pth")
    vietocr_weights_url: str = "https://vocr.vn/data/vietocr/vgg_transformer.pth"
    vietocr_weights_sha256: str = (
        "380512193a8b6cbf6fad80deacdc9b6939d10d473d199892fc6408d13775ea59"
    )
    mineru_config: Path = Path("/models/mineru.json")
    model_download_enabled: bool = True
    max_checkpoint_bytes: int = 1024 * 1024 * 1024
    model_download_timeout_seconds: int = 3600
    migrations_dir: Path = Path(__file__).resolve().with_name("migrations")

    @field_validator(
        "max_source_bytes",
        "max_pdf_pages",
        "max_image_pixels",
        "max_office_entries",
        "max_office_uncompressed_bytes",
        "max_office_compression_ratio",
        "max_api_body_bytes",
        "max_command_bytes",
        "max_checkpoint_bytes",
        "model_download_timeout_seconds",
        "s3_connect_timeout_seconds",
        "s3_read_timeout_seconds",
        "debug_retention_days",
        "reconcile_interval_seconds",
        "outbox_lock_seconds",
        "outbox_retry_seconds",
        "lease_seconds",
        "heartbeat_seconds",
        "hard_timeout_seconds",
        "max_attempts",
    )
    @classmethod
    def positive_limits(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("resource limits must be positive")
        return value

    @field_validator("dispatcher_poll_seconds")
    @classmethod
    def positive_poll_interval(cls, value: float) -> float:
        if value <= 0:
            raise ValueError("dispatcher poll interval must be positive")
        return value

    @field_validator("worker_metrics_port", "dispatcher_metrics_port")
    @classmethod
    def valid_port(cls, value: int) -> int:
        if not 1 <= value <= 65535:
            raise ValueError("metrics port must be between 1 and 65535")
        return value

    @field_validator("worker_id", "dispatcher_id")
    @classmethod
    def safe_runtime_id(cls, value: str) -> str:
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,128}", value):
            raise ValueError("runtime identity contains unsafe characters")
        return value

    @field_validator("vietocr_weights_sha256")
    @classmethod
    def valid_sha256(cls, value: str) -> str:
        if not re.fullmatch(r"[0-9a-f]{64}", value):
            raise ValueError("VietOCR weights checksum must be lowercase SHA-256")
        return value

    @staticmethod
    def _validate_bucket_name(value: str) -> str:
        if (
            not 3 <= len(value) <= 63
            or not re.fullmatch(r"[a-z0-9][a-z0-9.-]*[a-z0-9]", value)
            or ".." in value
            or ".-" in value
            or "-." in value
        ):
            raise ValueError("invalid S3 bucket name")
        try:
            ipaddress.ip_address(value)
        except ValueError:
            return value
        raise ValueError("S3 bucket name must not be an IP address")

    @field_validator("results_bucket", "debug_bucket")
    @classmethod
    def valid_service_bucket(cls, value: str) -> str:
        return cls._validate_bucket_name(value)

    @field_validator("api_bind_host")
    @classmethod
    def valid_api_bind_host(cls, value: str) -> str:
        try:
            address = ipaddress.ip_address(value)
        except ValueError as exc:
            raise ValueError("OCR_API_BIND_HOST must be an IPv4 address") from exc
        if address.version != 4 or not (address.is_loopback or address.is_unspecified):
            raise ValueError(
                "OCR_API_BIND_HOST must be loopback or the IPv4 unspecified address"
            )
        return value

    @property
    def allowed_source_prefixes(self) -> tuple[tuple[str, str], ...]:
        entries: list[tuple[str, str]] = []
        for raw in self.source_allowlist.split(","):
            raw = raw.strip()
            if not raw:
                continue
            bucket, separator, prefix = raw.partition(":")
            if not separator or not bucket:
                raise ValueError(
                    "OCR_SOURCE_ALLOWLIST entries must use bucket:prefix"
                )
            prefix = prefix.lstrip("/")
            try:
                self._validate_bucket_name(bucket)
            except ValueError as exc:
                raise ValueError(
                    "OCR_SOURCE_ALLOWLIST contains an invalid bucket"
                ) from exc
            if (
                not prefix
                or not prefix.endswith("/")
                or any(ord(character) < 32 or ord(character) == 127 for character in prefix)
            ):
                raise ValueError(
                    "OCR_SOURCE_ALLOWLIST prefixes must be non-empty and end with /"
                )
            entries.append((bucket, prefix))
        if not entries:
            raise ValueError("OCR_SOURCE_ALLOWLIST must not be empty")
        return tuple(entries)

    @property
    def retry_delays(self) -> tuple[int, ...]:
        values = tuple(int(item.strip()) for item in self.retry_delays_seconds.split(","))
        if len(values) != self.max_attempts - 1 or any(value <= 0 for value in values):
            raise ValueError(
                "OCR_RETRY_DELAYS_SECONDS must contain max_attempts - 1 positive values"
            )
        return values

    @property
    def trusted_hosts(self) -> list[str]:
        hosts = [host.strip() for host in self.trusted_hosts_csv.split(",") if host.strip()]
        if not hosts or any("/" in host or "\\" in host for host in hosts):
            raise ValueError("OCR_TRUSTED_HOSTS_CSV contains an invalid host")
        return hosts

    @model_validator(mode="after")
    def validate_cross_field_invariants(self) -> Self:
        # Resolve computed settings now so bad deployment configuration fails at
        # process startup instead of on the first request or retry.
        _ = self.allowed_source_prefixes
        _ = self.retry_delays
        _ = self.trusted_hosts
        if self.heartbeat_seconds >= self.lease_seconds:
            raise ValueError("OCR_HEARTBEAT_SECONDS must be smaller than OCR_LEASE_SECONDS")
        if self.results_bucket == self.debug_bucket:
            raise ValueError("result and debug buckets must be different")
        source_buckets = {bucket for bucket, _ in self.allowed_source_prefixes}
        service_buckets = {self.results_bucket, self.debug_bucket}
        if source_buckets & service_buckets:
            raise ValueError(
                "source buckets must be different from result and debug buckets"
            )
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
