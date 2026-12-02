from __future__ import annotations

import logging

from .logging_utils import configure_logging
from .settings import get_settings
from .storage import ObjectStorage


LOGGER = logging.getLogger("ocr.storage_init")


def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    storage = ObjectStorage(settings)

    source_buckets = sorted({bucket for bucket, _ in settings.allowed_source_prefixes})
    for bucket in [*source_buckets, settings.results_bucket, settings.debug_bucket]:
        storage.ensure_bucket(bucket)
    for bucket in source_buckets:
        storage.enable_bucket_versioning(bucket)

    # put_bucket_lifecycle_configuration replaces the full configuration. The
    # debug bucket is service-owned, so repeated deployment stays idempotent.
    storage.configure_debug_lifecycle()
    LOGGER.info(
        "object storage initialized",
        extra={
            "source_buckets": source_buckets,
            "results_bucket": settings.results_bucket,
            "debug_bucket": settings.debug_bucket,
            "debug_retention_days": settings.debug_retention_days,
        },
    )


if __name__ == "__main__":
    main()
