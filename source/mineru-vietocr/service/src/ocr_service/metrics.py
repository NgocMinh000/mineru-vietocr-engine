from prometheus_client import Counter, Gauge, Histogram


JOBS_CREATED = Counter("ocr_jobs_created_total", "OCR jobs created")
JOBS_REUSED = Counter("ocr_jobs_reused_total", "Idempotently reused OCR jobs")
JOBS_COMPLETED = Counter("ocr_jobs_completed_total", "OCR jobs completed")
JOBS_FAILED = Counter(
    "ocr_jobs_failed_total", "OCR jobs failed", labelnames=("error_code",)
)
JOBS_RETRIED = Counter(
    "ocr_jobs_retried_total", "OCR job retries", labelnames=("error_code",)
)
JOB_DURATION = Histogram(
    "ocr_job_duration_seconds",
    "End-to-end worker processing duration",
    buckets=(1, 5, 15, 30, 60, 120, 300, 600, 1800, 3600),
)
DOCUMENT_PAGES = Histogram(
    "ocr_document_pages", "Pages per OCR document", buckets=(1, 2, 5, 10, 20, 50, 100, 200)
)
ARTIFACT_BYTES = Counter("ocr_artifact_bytes_total", "Uploaded artifact bytes")
WORKER_READY = Gauge("ocr_worker_ready", "Whether the GPU worker is ready")
OUTBOX_PENDING = Gauge("ocr_outbox_pending", "Unpublished PostgreSQL outbox events")
COMMAND_QUEUE_DEPTH = Gauge("ocr_command_queue_depth", "Ready OCR document commands")
GPU_MEMORY_ALLOCATED = Gauge(
    "ocr_gpu_memory_allocated_bytes", "Torch CUDA memory currently allocated"
)
GPU_MEMORY_RESERVED = Gauge(
    "ocr_gpu_memory_reserved_bytes", "Torch CUDA memory currently reserved"
)
