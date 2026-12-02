from __future__ import annotations

import pytest
from typing import Any

from ocr_service.settings import Settings


def settings(**overrides: Any) -> Settings:
    return Settings(
        internal_token="0123456789abcdef0123456789abcdef",
        _env_file=None,
        **overrides,
    )


def test_source_allowlist_parsing() -> None:
    value = settings(source_allowlist="documents:incoming/,archive:ready/")
    assert value.allowed_source_prefixes == (
        ("documents", "incoming/"),
        ("archive", "ready/"),
    )


def test_invalid_source_allowlist_is_rejected_at_startup() -> None:
    with pytest.raises(ValueError, match="bucket:prefix"):
        settings(source_allowlist="documents")


def test_source_allowlist_requires_a_directory_prefix() -> None:
    with pytest.raises(ValueError, match="end with /"):
        settings(source_allowlist="documents:incoming")


def test_retry_schedule_must_match_attempt_count() -> None:
    assert settings().retry_delays == (60, 300, 1800)
    with pytest.raises(ValueError, match="max_attempts"):
        settings(retry_delays_seconds="10,20")


def test_heartbeat_must_be_shorter_than_lease() -> None:
    with pytest.raises(ValueError, match="smaller"):
        settings(heartbeat_seconds=120, lease_seconds=120)


@pytest.mark.parametrize(
    "bucket",
    ["ab", "UPPERCASE", "127.0.0.1", "bad..bucket", "bad.-bucket"],
)
def test_service_bucket_names_are_validated_at_startup(bucket: str) -> None:
    with pytest.raises(ValueError, match="bucket"):
        settings(results_bucket=bucket)


@pytest.mark.parametrize("service_bucket", ["ocr-results", "ocr-debug"])
def test_source_bucket_must_not_overlap_service_buckets(service_bucket: str) -> None:
    with pytest.raises(ValueError, match="source buckets must be different"):
        settings(source_allowlist=f"{service_bucket}:incoming/")
