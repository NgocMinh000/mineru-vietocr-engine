# Error catalog và retry policy

Client và consumer phải dựa vào `error_code`, không dựa vào chuỗi message.

## Lỗi input/permanent

| Code | HTTP khi create | Worker retry | Nguyên nhân/khắc phục |
|---|---:|---:|---|
| `UNAUTHORIZED` | 401 | Không | Sai/mất Bearer token |
| `INVALID_IDEMPOTENCY_KEY` | 400 | Không | Key thiếu, sai độ dài hoặc control character |
| `IDEMPOTENCY_CONFLICT` | 409 | Không | Cùng key nhưng payload khác; dùng lại payload cũ hoặc key revision mới |
| `SOURCE_FORBIDDEN` | 403 | Không | Bucket/prefix ngoài allowlist hoặc S3 deny |
| `SOURCE_NOT_FOUND` | 404 | Không | Object/version không tồn tại |
| `SOURCE_CHANGED` | 409 khi create, terminal khi worker | Không | ETag/size khác so với lúc submit |
| `SOURCE_TOO_LARGE` | 413 | Không | Quá 250 MB mặc định |
| `UNSUPPORTED_FORMAT` | 415 | Không | Extension/format không nằm trong V1 |
| `DOCUMENT_TOO_LONG` | Terminal | Không | Worker phát hiện PDF quá 200 trang sau khi tải nguồn |
| `IMAGE_TOO_LARGE` | Terminal | Không | Worker phát hiện ảnh quá 80 megapixel/Pillow decompression limit |
| `MULTI_FRAME_IMAGE_UNSUPPORTED` | terminal | Không | GIF động hoặc TIFF nhiều trang |
| `UNSAFE_ARCHIVE` | terminal | Không | OOXML zip-bomb/path traversal/encrypted/symlink/macro/embedded object |
| `CORRUPT_SOURCE` | terminal | Không | PDF/ảnh/OOXML/TXT hỏng hoặc TXT không phải UTF‑8 |
| `JOB_NOT_FOUND` | 404 | Không | UUID không tồn tại |
| `JOB_NOT_CANCELABLE` | 409 | Không | Job đã chạy hoặc terminal |

Validation Pydantic trả HTTP 422 trước khi tạo job và không có worker retry.

## Lỗi retryable

| Code | Retry | Hành vi |
|---|---:|---|
| `GPU_OOM` | Tối đa 1 retry OOM | Persist attempt, ACK, restart worker; OOM lần hai fail |
| `WORKER_TIMEOUT` | Theo attempt còn lại | Timeout 60 phút, restart worker |
| `WORKER_LEASE_EXPIRED` | Theo attempt còn lại | Dispatcher phục hồi lease mất heartbeat |
| `WORKER_ERROR` | Tối đa tổng 4 attempt | Lỗi runtime chưa phân loại |
| `INTERNAL_ERROR`/retryable service error | Tối đa tổng 4 attempt | MinIO/network/database hoặc MinerU runtime |

Lịch mặc định: attempt 1 ngay, sau đó 60s → 300s → 1800s. Nếu PostgreSQL lỗi
trước khi ghi `retrying|failed`, worker không ACK; RabbitMQ redeliver sau khi
channel/process đóng.

## Poison command/DLQ

Command quá 16 KiB, JSON/schema sai hoặc trỏ tới job không tồn tại bị reject
không requeue và đi vào `ocr.dead.v1`. Đây là lỗi producer/data integrity, không
phải lỗi OCR. SRE phải xem DLQ, log và outbox trước khi replay.

## Quyết định phía caller

- HTTP timeout/5xx khi POST: retry đúng `Idempotency-Key` và payload.
- `409 IDEMPOTENCY_CONFLICT`: không retry tự động với cùng key.
- `429`: V1 không phát sinh nội bộ; reverse proxy có thể thêm rate limit.
- Job `retrying`: không tạo job mới.
- Job `failed` do input: sửa source và submit revision/key mới.
- Job `failed` do hạ tầng sau hết attempt: SRE xác nhận hạ tầng ổn định rồi mới
  submit/requeue theo runbook.
